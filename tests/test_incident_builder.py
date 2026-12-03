"""Unit tests for ``core.incident_builder.build_incidents`` (incident path)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

import pytest

from core.baseline_detector import detect_drift
from core.correlation_engine import (
    CorrelationReport,
    CorrelationResult,
    SharedKey,
    TimeDelta,
    correlate_events,
)
from core.event_schema import DriftAlert, EventType, IncidentStatus, NormalizedEvent, Severity
from core.incident_builder import (
    SEQUENCE_PREFIX,
    IncidentBuildResult,
    build_incidents,
    contains_forbidden_wording,
)
from tests.scenario_helpers import load_scenario

T0 = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)

CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
CASCADE_SEQUENCE = (
    "Probable sequence (correlated, not proven): "
    "process drift first observed at 2026-12-01T10:00:00Z (cascade-proc-01); "
    "then network drift at 2026-12-01T10:00:17Z (cascade-net-01, +17.0 s); "
    "then heartbeat drift at 2026-12-01T10:00:34Z (cascade-hb-01, +17.0 s)."
)


def make_event(
    event_id: str,
    event_type: EventType = EventType.PROCESS,
    seconds: float = 0,
    *,
    service: str = "svc-a",
    process: str = "proc-a",
    host: str = "host-1",
    source: str | None = None,
    metrics: dict[str, float] | None = None,
) -> NormalizedEvent:
    return NormalizedEvent(
        event_id=event_id,
        event_type=event_type,
        source=source or f"{event_type.value}-collector",
        timestamp=T0 + timedelta(seconds=seconds),
        host_id=host,
        service_id=service,
        process_id=process,
        metrics=metrics or {},
    )


def make_result(
    events: Sequence[NormalizedEvent],
    *,
    severity: Severity = Severity.HIGH,
    window_seconds: int = 60,
    alert_ids: tuple[str, ...] = (),
) -> CorrelationResult:
    """Hand-build a result shaped like ``correlate_events`` output."""
    members = sorted(events, key=lambda event: (event.timestamp, event.event_id))
    first = members[0]
    deltas = tuple(
        TimeDelta(
            earlier_event_id=earlier.event_id,
            later_event_id=later.event_id,
            delta_seconds=(later.timestamp - earlier.timestamp).total_seconds(),
        )
        for earlier, later in zip(members, members[1:])
    )
    return CorrelationResult(
        group_id=f"{first.event_id}:{first.timestamp.isoformat()}",
        severity=severity,
        sources=tuple(sorted({event.source for event in members})),
        event_ids=tuple(event.event_id for event in members),
        alert_ids=alert_ids,
        shared_keys=(SharedKey(key="host_id", value=first.host_id),),
        window_start=first.timestamp,
        window_end=members[-1].timestamp,
        time_deltas=deltas,
        rule_ids=("CORR-ENTITY-LINK", "CORR-SEVERITY-LADDER"),
        explanations=("Hand-built evidence group for a unit test.",),
        window_seconds=window_seconds,
    )


def build(
    result: CorrelationResult,
    events: Sequence[NormalizedEvent],
    alerts: Sequence[DriftAlert] = (),
) -> IncidentBuildResult:
    return build_incidents(CorrelationReport(results=(result,)), events, alerts)


def assert_build_raises(
    result: CorrelationResult, events: Sequence[NormalizedEvent], *names: str
) -> None:
    """Building must raise ``ValueError`` naming the group and every given name."""
    with pytest.raises(ValueError) as excinfo:
        build(result, events)
    message = str(excinfo.value)
    for name in (result.group_id, *names):
        assert name in message


class CascadeBuild(NamedTuple):
    events: list[NormalizedEvent]
    alerts: list[DriftAlert]
    report: CorrelationReport
    built: IncidentBuildResult


@pytest.fixture(scope="module")
def cascade() -> CascadeBuild:
    events = load_scenario("cascading_failure")
    alerts = [alert for event in events for alert in detect_drift(event)]
    report = correlate_events(events)
    return CascadeBuild(events, alerts, report, build_incidents(report, events, alerts))


# ---- cascading_failure fixture ---------------------------------------------


def test_cascade_yields_one_incident_with_a_deterministic_id(cascade: CascadeBuild) -> None:
    """Validates: Requirements 1.2, 1.3, 1.14."""
    assert cascade.built.findings == ()
    assert [r.incident.incident_id for r in cascade.built.incidents] == [CASCADE_INCIDENT_ID]
    assert build_incidents(cascade.report, cascade.events, cascade.alerts) == cascade.built
    reordered = list(reversed(cascade.events))
    assert build_incidents(cascade.report, reordered, cascade.alerts) == cascade.built


def test_cascade_evidence_and_alert_ids_follow_the_result(cascade: CascadeBuild) -> None:
    """Validates: Requirements 1.4, 1.10."""
    (record,) = cascade.built.incidents
    (result,) = cascade.report.results
    incident = record.incident
    assert record.correlation == result

    assert incident.evidence_event_ids == list(result.event_ids)
    assert len(incident.evidence_event_ids) == 20
    by_id = {event.event_id: event for event in cascade.events}
    order = [(by_id[event_id].timestamp, event_id) for event_id in incident.evidence_event_ids]
    assert order == sorted(order)

    assert incident.alert_ids == list(result.alert_ids)
    assert len(incident.alert_ids) == 40
    assert [alert.alert_id for alert in record.alerts] == sorted(incident.alert_ids)


def test_cascade_copies_severity_window_and_entity_keys(cascade: CascadeBuild) -> None:
    """Validates: Requirements 1.5, 1.6."""
    incident = cascade.built.incidents[0].incident
    assert incident.severity == Severity.CRITICAL
    assert incident.start_time == datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    assert incident.end_time == datetime(2026, 12, 1, 10, 0, 49, tzinfo=timezone.utc)
    assert incident.correlation_window_seconds == 60
    assert incident.status == IncidentStatus.OPEN
    assert incident.causal_status == "unproven"
    assert (incident.host_id, incident.service_id, incident.process_id) == (
        "stitchguard-host-01",
        "checkout-worker",
        "pid-2048",
    )
    assert incident.title == "Correlated critical drift on checkout-worker across 3 sources"


def test_cascade_sequence_steps_run_process_network_heartbeat(cascade: CascadeBuild) -> None:
    """Validates: Requirements 1.8."""
    record = cascade.built.incidents[0]
    assert [(s.event_type, s.first_event_id, s.offset_seconds) for s in record.sequence] == [
        (EventType.PROCESS, "cascade-proc-01", 0.0),
        (EventType.NETWORK, "cascade-net-01", 17.0),
        (EventType.HEARTBEAT, "cascade-hb-01", 17.0),
    ]
    assert record.event_types == (EventType.PROCESS, EventType.NETWORK, EventType.HEARTBEAT)


def test_cascade_cross_lane_links_carry_group_id_and_delta(cascade: CascadeBuild) -> None:
    """Validates: Requirements 1.10."""
    record = cascade.built.incidents[0]
    group_id = record.correlation.group_id
    links = [
        (
            link.group_id,
            link.earlier_event_id,
            link.later_event_id,
            link.earlier_type,
            link.later_type,
            link.delta_seconds,
        )
        for link in record.cross_lane_links
    ]
    assert links == [
        (group_id, "cascade-proc-06", "cascade-net-01", EventType.PROCESS, EventType.NETWORK, 5.0),
        (group_id, "cascade-net-07", "cascade-hb-01", EventType.NETWORK, EventType.HEARTBEAT, 4.0),
    ]


def test_cascade_explanation_text(cascade: CascadeBuild) -> None:
    """Validates: Requirements 1.8, 1.9."""
    record = cascade.built.incidents[0]
    explanation = record.incident.explanation
    assert explanation.startswith(SEQUENCE_PREFIX)
    assert explanation == " ".join((CASCADE_SEQUENCE, *record.correlation.explanations))
    assert (
        "These events are correlated because they share host_id=stitchguard-host-01 and "
        "process_entity=pid-2048 and service_id=checkout-worker."
    ) in explanation
    assert "Evidence spans" not in explanation
    assert not contains_forbidden_wording(explanation)
    assert not contains_forbidden_wording(record.incident.title)


# ---- hand-built results: fields --------------------------------------------


def test_incident_id_uses_first_event_by_timestamp_then_id() -> None:
    """Validates: Requirements 1.3."""
    events = [
        make_event("b-proc"),
        make_event("a-net", EventType.NETWORK),
        make_event("c-hb", EventType.HEARTBEAT, 3),
    ]
    built = build(make_result(events), events)
    assert built.incidents[0].incident.incident_id == "INC-a-net-20260304T050607Z"


@pytest.mark.parametrize("severity", [Severity.HIGH, Severity.CRITICAL])
def test_severity_and_window_are_copied_unchanged(severity: Severity) -> None:
    """Validates: Requirements 1.5, 1.12."""
    events = [make_event("e1"), make_event("e2", EventType.NETWORK, 30)]
    result = make_result(events, severity=severity, window_seconds=300)
    incident = build(result, events).incidents[0].incident
    assert incident.severity == severity
    assert (incident.start_time, incident.end_time) == (result.window_start, result.window_end)
    assert incident.correlation_window_seconds == 300


def test_alert_ids_are_copied_and_only_member_alerts_are_attached() -> None:
    """Validates: Requirements 1.4, 1.10."""
    hot = make_event("e1", metrics={"cpu_pct": 95})
    events = [hot, make_event("e2", EventType.NETWORK, 5)]
    member_alerts = detect_drift(hot)
    assert member_alerts
    outsider = detect_drift(make_event("e9", seconds=9, metrics={"cpu_pct": 95}))
    alert_ids = tuple(sorted(alert.alert_id for alert in member_alerts)) + ("zz-unsupplied",)

    record = build(
        make_result(events, alert_ids=alert_ids), events, [*outsider, *member_alerts]
    ).incidents[0]
    assert record.incident.alert_ids == list(alert_ids)
    assert record.alerts == tuple(sorted(member_alerts, key=lambda alert: alert.alert_id))


def test_sequence_steps_order_by_first_timestamp_then_lane() -> None:
    """Validates: Requirements 1.8, 1.10."""
    events = [
        make_event("hb-1", EventType.HEARTBEAT, 0),
        make_event("proc-1", EventType.PROCESS, 4),
        make_event("net-1", EventType.NETWORK, 4),
        make_event("proc-2", EventType.PROCESS, 6),
        make_event("hb-2", EventType.HEARTBEAT, 9),
    ]
    result = make_result(events)
    record = build(result, list(reversed(events))).incidents[0]

    assert [(s.event_type, s.first_event_id, s.offset_seconds) for s in record.sequence] == [
        (EventType.HEARTBEAT, "hb-1", 0.0),
        (EventType.PROCESS, "proc-1", 4.0),
        (EventType.NETWORK, "net-1", 0.0),
    ]
    assert record.incident.explanation.startswith(
        SEQUENCE_PREFIX
        + "heartbeat drift first observed at 2026-03-04T05:06:07Z (hb-1); "
        "then process drift at 2026-03-04T05:06:11Z (proc-1, +4.0 s); "
        "then network drift at 2026-03-04T05:06:11Z (net-1, +0.0 s)."
    )
    # The proc-1 -> proc-2 delta joins two process events, so it is not a cross-lane link.
    assert [
        (link.group_id, link.earlier_event_id, link.later_event_id, link.delta_seconds)
        for link in record.cross_lane_links
    ] == [
        (result.group_id, "hb-1", "net-1", 4.0),
        (result.group_id, "net-1", "proc-1", 0.0),
        (result.group_id, "proc-2", "hb-2", 3.0),
    ]


# ---- hand-built results: dominant service and process ----------------------


def test_dominant_service_is_the_one_with_more_evidence() -> None:
    """Validates: Requirements 1.6, 1.7."""
    events = [
        make_event("b1", EventType.PROCESS, 0, service="svc-b", process="proc-z"),
        make_event("a1", EventType.HEARTBEAT, 1, service="svc-a", process="proc-a"),
        make_event("b2", EventType.PROCESS, 2, service="svc-b", process="proc-z"),
        make_event("a2", EventType.HEARTBEAT, 3, service="svc-a", process="proc-a"),
        make_event("b3", EventType.NETWORK, 4, service="svc-b", process="proc-y"),
    ]
    incident = build(make_result(events), events).incidents[0].incident
    assert incident.service_id == "svc-b"
    # proc-a ties proc-z overall, but the process is chosen within svc-b.
    assert incident.process_id == "proc-z"
    assert incident.title == "Correlated high drift on svc-b across 3 sources"
    assert (
        "Evidence spans 2 services: svc-b (3 events), svc-a (2 events); "
        "incident keyed to svc-b."
    ) in incident.explanation
    assert (
        "Evidence spans 3 processes: proc-a (2 events), proc-z (2 events), proc-y (1 event); "
        "incident keyed to proc-z."
    ) in incident.explanation


def test_dominant_service_tie_takes_the_alphabetically_first() -> None:
    """Validates: Requirements 1.6, 1.7."""
    events = [
        make_event("b1", EventType.PROCESS, 0, service="svc-b", process="proc-a"),
        make_event("a1", EventType.NETWORK, 1, service="svc-a", process="proc-q"),
        make_event("b2", EventType.PROCESS, 2, service="svc-b", process="proc-a"),
        make_event("a2", EventType.NETWORK, 3, service="svc-a", process="proc-p"),
    ]
    incident = build(make_result(events), events).incidents[0].incident
    assert incident.service_id == "svc-a"
    assert incident.process_id == "proc-p"
    assert (
        "Evidence spans 2 services: svc-a (2 events), svc-b (2 events); "
        "incident keyed to svc-a."
    ) in incident.explanation
    assert (
        "Evidence spans 3 processes: proc-a (2 events), proc-p (1 event), proc-q (1 event); "
        "incident keyed to proc-p."
    ) in incident.explanation


# ---- ValueError paths ------------------------------------------------------


def test_missing_evidence_event_raises_naming_event_and_group() -> None:
    """Validates: Requirements 1.11."""
    events = [make_event("e1"), make_event("net-missing", EventType.NETWORK, 5)]
    assert_build_raises(make_result(events), events[:1], "net-missing")


def test_incident_with_fewer_than_two_events_raises() -> None:
    """Validates: Requirements 1.12."""
    events = [make_event("solo")]
    assert_build_raises(make_result(events, severity=Severity.CRITICAL), events, "at least 2")


def test_window_seconds_above_incident_limit_raises() -> None:
    """Validates: Requirements 1.12."""
    events = [make_event("e1"), make_event("e2", EventType.NETWORK, 5)]
    assert_build_raises(make_result(events, window_seconds=301), events, "301")


def test_info_severity_result_raises() -> None:
    """Validates: Requirements 1.2, 2.1."""
    events = [make_event("e1"), make_event("e2", EventType.NETWORK, 5)]
    assert_build_raises(make_result(events, severity=Severity.INFO), events, "info")


def test_evidence_across_several_hosts_raises() -> None:
    """Validates: Requirements 1.6."""
    events = [make_event("e1", host="host-1"), make_event("e2", EventType.NETWORK, 5, host="host-2")]
    assert_build_raises(make_result(events), events, "host-1", "host-2")


@pytest.mark.parametrize(
    ("service", "second_process", "field", "word"),
    [
        ("cause-svc", "proc-a", "title", "cause"),
        ("svc-a", "causing-proc", "explanation", "causing"),
    ],
)
def test_identifier_that_introduces_forbidden_wording_is_refused(
    service: str, second_process: str, field: str, word: str
) -> None:
    """Validates: Requirements 1.9."""
    events = [
        make_event("e1", service=service, process="proc-a"),
        make_event("e2", EventType.NETWORK, 5, service=service, process=second_process),
    ]
    assert_build_raises(make_result(events), events, field, "forbidden wording", repr(word))


def test_finding_source_that_introduces_correlated_is_refused() -> None:
    """Validates: Requirements 2.5."""
    events = [make_event("e1", EventType.NETWORK, source="correlated-feed")]
    assert_build_raises(
        make_result(events, severity=Severity.WARNING), events, "explanation", "'correlated'"
    )


# ---- contains_forbidden_wording --------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The spike caused the outage.",
        "Root Cause Confirmed",
        "a cause",
        "CAUSES",
        "causing drift",
    ],
)
def test_contains_forbidden_wording_flags_cause_forms(text: str) -> None:
    """Validates: Requirements 1.9."""
    assert contains_forbidden_wording(text)


@pytest.mark.parametrize(
    "text",
    [
        "These events are correlated because they share host_id=host-1.",
        "BECAUSE",
        "correlated, not proven",
        "",
    ],
)
def test_contains_forbidden_wording_ignores_because(text: str) -> None:
    """Validates: Requirements 1.9."""
    assert not contains_forbidden_wording(text)
