"""Isolated-signal wording: a WARNING finding is never described as correlated."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

import pytest

from core.baseline_detector import detect_drift
from core.correlation_engine import (
    CorrelationReport,
    CorrelationResult,
    SharedKey,
    correlate_events,
)
from core.event_schema import EventType, NormalizedEvent, Severity
from core.incident_builder import (
    ISOLATED_LABEL,
    IncidentBuildResult,
    IsolatedFinding,
    build_incidents,
    contains_forbidden_wording,
    isolated_signal_text,
)
from tests.scenario_helpers import load_scenario

ISOLATED_ANOMALY_TEXT = (
    "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat "
    "evidence. Not escalated."
)
ENGINE_SENTENCE = "These events are correlated"
T0 = datetime(2026, 5, 6, 7, 8, 9, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def isolated() -> tuple[CorrelationReport, IncidentBuildResult]:
    events = load_scenario("isolated_anomaly")
    alerts = [alert for event in events for alert in detect_drift(event)]
    report = correlate_events(events)
    return report, build_incidents(report, events, alerts)


def test_isolated_anomaly_finding_uses_the_isolated_signal_text(
    isolated: tuple[CorrelationReport, IncidentBuildResult],
) -> None:
    """Validates: Requirements 2.3, 2.5, 13.8."""
    _, built = isolated
    assert built.incidents == ()
    (finding,) = built.findings
    assert finding.finding_id == "FND-isolated-net-03-20261201T100028Z"
    assert finding.event_ids == ("isolated-net-03",)
    assert finding.severity == Severity.WARNING
    assert finding.label == ISOLATED_LABEL
    assert finding.explanation == ISOLATED_ANOMALY_TEXT
    assert "correlated" not in finding.explanation.lower()
    assert not contains_forbidden_wording(finding.explanation)


def test_isolated_anomaly_finding_drops_the_engine_explanations(
    isolated: tuple[CorrelationReport, IncidentBuildResult],
) -> None:
    """Validates: Requirements 2.3."""
    report, built = isolated
    (result,) = report.results
    # Precondition: the engine's own explanation claims correlation.
    assert any(sentence.startswith(ENGINE_SENTENCE) for sentence in result.explanations)

    assert "explanations" not in IsolatedFinding.model_fields
    dumped = built.findings[0].model_dump_json()
    for sentence in result.explanations:
        assert sentence not in dumped


@pytest.mark.parametrize(
    ("sources", "present", "expected"),
    [
        (
            ("process-collector",),
            [EventType.NETWORK, EventType.PROCESS],
            "Isolated signal: 1 source (process-collector), no corroborating heartbeat "
            "evidence. Not escalated.",
        ),
        (
            ("heartbeat-monitor", "process-collector"),
            [EventType.HEARTBEAT, EventType.PROCESS],
            "Isolated signal: 2 sources (heartbeat-monitor, process-collector), "
            "no corroborating network evidence. Not escalated.",
        ),
        (
            ("host-agent",),
            [EventType.HEARTBEAT, EventType.NETWORK, EventType.PROCESS],
            "Isolated signal: 1 source (host-agent), no corroborating evidence from another "
            "source. Not escalated.",
        ),
    ],
    ids=["two-types", "two-types-two-sources", "all-types"],
)
def test_isolated_signal_text_variants(
    sources: tuple[str, ...], present: Iterable[EventType], expected: str
) -> None:
    """Validates: Requirements 2.3, 2.4, 2.5."""
    text = isolated_signal_text(sources, present)
    assert text == expected
    assert "correlated" not in text.lower()
    assert not contains_forbidden_wording(text)


def _agent_event(event_id: str, event_type: EventType, seconds: float) -> NormalizedEvent:
    return NormalizedEvent(
        event_id=event_id,
        event_type=event_type,
        source="host-agent",
        timestamp=T0 + timedelta(seconds=seconds),
        host_id="host-1",
        service_id="svc-a",
        process_id="proc-a",
    )


def test_warning_result_with_correlated_explanations_yields_a_finding_without_them() -> None:
    """Validates: Requirements 2.1, 2.3, 2.4, 2.5."""
    events = [
        _agent_event("agent-hb", EventType.HEARTBEAT, 0),
        _agent_event("agent-net", EventType.NETWORK, 2),
        _agent_event("agent-proc", EventType.PROCESS, 4),
    ]
    explanations = (
        "These events are correlated because they share host_id=host-1.",
        "The correlated alerts came from 1 distinct source: host-agent.",
    )
    result = CorrelationResult(
        group_id=f"agent-hb:{T0.isoformat()}",
        severity=Severity.WARNING,
        sources=("host-agent",),
        event_ids=tuple(event.event_id for event in events),
        alert_ids=(),
        shared_keys=(SharedKey(key="host_id", value="host-1"),),
        window_start=T0,
        window_end=T0 + timedelta(seconds=4),
        time_deltas=(),
        rule_ids=("CORR-ENTITY-LINK", "CORR-SEVERITY-LADDER"),
        explanations=explanations,
        window_seconds=60,
    )

    built = build_incidents(CorrelationReport(results=(result,)), events)
    assert built.incidents == ()
    (finding,) = built.findings
    assert finding.finding_id == "FND-agent-hb-20260506T070809Z"
    assert finding.event_types == (EventType.HEARTBEAT, EventType.NETWORK, EventType.PROCESS)
    assert finding.explanation == (
        "Isolated signal: 1 source (host-agent), no corroborating evidence from another "
        "source. Not escalated."
    )
    for sentence in explanations:
        assert sentence not in finding.explanation
    assert "correlated" not in finding.explanation.lower()
