"""Property test for incident evidence and wording (incident-autopsy-and-safe-response).

Generated events run through the same chain the pipeline uses:
``correlate_events`` -> ``detect_drift`` per valid event -> ``build_incidents``.
The expected values (Dominant_Service, Isolated_Signal_Text, ID format,
Forbidden_Wording) are recomputed here from the requirement definitions
instead of reusing the builder's helpers.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from config import DEFAULT_BASELINE_RULES
from core.baseline_detector import detect_drift
from core.correlation_engine import correlate_events
from core.event_schema import EventType, IncidentStatus, NormalizedEvent, Severity
from core.incident_builder import build_incidents
from tests.strategies_drift import (
    BASE_TIME,
    MAX_EVENTS,
    event_types,
    hosts,
    numeric_values,
    processes,
    services,
    sources,
)

# Offsets span one and a half 60 s correlation windows, so one example can hold
# several groups as well as groups that just fit a window.
MAX_OFFSET_MILLISECONDS = 90_000

_RULES_BY_TYPE = {
    event_type: tuple(
        rule for rule in DEFAULT_BASELINE_RULES if rule.event_type == event_type.value
    )
    for event_type in EventType
}

# Independent statement of Forbidden_Wording from the glossary.
_FORBIDDEN = re.compile(r"\b(?:cause|caused|causes|causing)\b|\broot\s+cause\b", re.IGNORECASE)
_SEQUENCE_PREFIX = "Probable sequence (correlated, not proven): "
_LANES = ("process", "network", "heartbeat")
_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
_INCIDENT_SEVERITIES = {Severity.HIGH, Severity.CRITICAL}


@st.composite
def _metric_maps(draw: st.DrawFn, event_type: EventType) -> dict[str, int | float]:
    """Draw 1..2 rule metrics for the type, often at or above a threshold."""
    rules = draw(
        st.lists(
            st.sampled_from(_RULES_BY_TYPE[event_type]),
            min_size=1,
            max_size=2,
            unique_by=lambda rule: rule.rule_id,
        )
    )
    metrics: dict[str, int | float] = {}
    for rule in rules:
        metrics[rule.metric_name] = draw(
            st.one_of(
                st.sampled_from(
                    [rule.baseline_value, rule.warning_threshold, rule.critical_threshold]
                ),
                st.floats(
                    min_value=float(rule.warning_threshold),
                    max_value=float(rule.critical_threshold) * 2 + 1,
                    allow_nan=False,
                    allow_infinity=False,
                ),
                numeric_values,
            )
        )
    return metrics


@st.composite
def _event_batches(
    draw: st.DrawFn,
) -> tuple[tuple[NormalizedEvent, ...], tuple[NormalizedEvent, ...]]:
    """Draw unique-ID events plus a permutation of the same events.

    Entity values come from the shared three-value strategies, so groups that
    span several services or processes, and count ties between them, occur.
    Hosts and sources come from a small per-batch pool: a one-source pool gives
    WARNING groups that span several event types, a larger pool gives HIGH and
    CRITICAL groups. Identifiers ("evt-N", "host-a", "svc-1", "proc-1",
    "src-network") cannot form Forbidden_Wording or "correlated".
    """
    count = draw(st.integers(min_value=0, max_value=MAX_EVENTS))
    host_pool = draw(st.lists(hosts, min_size=1, max_size=2, unique=True))
    source_pool = draw(st.lists(sources, min_size=1, max_size=3, unique=True))
    events: list[NormalizedEvent] = []
    for index in range(count):
        event_type = draw(event_types)
        offset = draw(st.integers(min_value=0, max_value=MAX_OFFSET_MILLISECONDS))
        events.append(
            NormalizedEvent(
                event_id=f"evt-{index}",
                event_type=event_type,
                source=draw(st.sampled_from(source_pool)),
                timestamp=BASE_TIME + timedelta(milliseconds=offset),
                host_id=draw(st.sampled_from(host_pool)),
                service_id=draw(services),
                process_id=draw(processes),
                metrics=draw(_metric_maps(event_type)),
                attributes={},
            )
        )
    permuted = draw(st.permutations(events))
    return tuple(events), tuple(permuted)


def _expected_dominant(values: Iterable[str]) -> str:
    """Highest count wins; ties go to the alphabetically first value."""
    counts = Counter(values)
    top = max(counts.values())
    return sorted(value for value, count in counts.items() if count == top)[0]


def _expected_isolated_text(result_sources: Sequence[str], present: set[str]) -> str:
    """Isolated_Signal_Text as defined in the glossary and requirement 2.4."""
    missing = [lane for lane in _LANES if lane not in present]
    noun = "source" if len(result_sources) == 1 else "sources"
    head = f"Isolated signal: {len(result_sources)} {noun} ({', '.join(result_sources)}), "
    if missing:
        return head + f"no corroborating {' or '.join(missing)} evidence. Not escalated."
    return head + "no corroborating evidence from another source. Not escalated."


# Feature: incident-autopsy-and-safe-response, Property 3: Incidents always have
# multi-event evidence and careful wording
@settings(max_examples=50)
@given(batch=_event_batches())
def test_incidents_have_multi_event_evidence_and_careful_wording(
    batch: tuple[tuple[NormalizedEvent, ...], tuple[NormalizedEvent, ...]],
) -> None:
    """**Validates: Requirements 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 1.9, 1.14, 2.1, 2.3, 2.5, 13.4**"""
    events, permuted = batch
    report = correlate_events(events)
    invalid_ids = {entry.event_id for entry in report.invalid_events}
    alerts = tuple(
        alert
        for event in events
        if event.event_id not in invalid_ids
        for alert in detect_drift(event)
    )
    built = build_incidents(report, events, alerts)
    by_id = {event.event_id: event for event in events}

    # 1.2, 2.1: one record per result, routed by severity, never both.
    escalated = [r for r in report.results if r.severity in _INCIDENT_SEVERITIES]
    warnings = [r for r in report.results if r.severity == Severity.WARNING]
    assert len(escalated) + len(warnings) == len(report.results)
    assert sorted(record.correlation.group_id for record in built.incidents) == sorted(
        result.group_id for result in escalated
    )
    finding_sets = sorted(finding.event_ids for finding in built.findings)
    assert finding_sets == sorted(result.event_ids for result in warnings)
    warning_groups = {result.group_id for result in warnings}
    assert all(
        record.correlation.group_id not in warning_groups for record in built.incidents
    )

    for record in built.incidents:
        result = record.correlation
        incident = record.incident
        members = [by_id[event_id] for event_id in result.event_ids]
        stamp = result.window_start.strftime(_STAMP_FORMAT)
        first = min(members, key=lambda event: (event.timestamp, event.event_id))

        # 1.3, 1.4: deterministic ID and evidence copied in (timestamp, event_id) order.
        assert incident.incident_id == f"INC-{first.event_id}-{stamp}"
        assert len(incident.evidence_event_ids) >= 2
        assert incident.evidence_event_ids == list(result.event_ids)
        assert incident.evidence_event_ids == [
            event.event_id
            for event in sorted(members, key=lambda event: (event.timestamp, event.event_id))
        ]
        assert incident.alert_ids == list(result.alert_ids)

        # 1.5: severity and window copied unchanged; status open; causation unproven.
        assert incident.severity == result.severity
        assert incident.severity in _INCIDENT_SEVERITIES
        assert incident.start_time == result.window_start
        assert incident.end_time == result.window_end
        assert incident.correlation_window_seconds == result.window_seconds
        assert incident.status == IncidentStatus.OPEN
        assert incident.causal_status == "unproven"

        # 1.6: shared host, Dominant_Service, Dominant_Process within that service.
        assert {event.host_id for event in members} == {incident.host_id}
        dominant_service = _expected_dominant(event.service_id for event in members)
        assert incident.service_id == dominant_service
        assert incident.process_id == _expected_dominant(
            event.process_id for event in members if event.service_id == dominant_service
        )

        # 1.8: one step per distinct type, at the type's first event, in time order.
        member_types = {event.event_type for event in members}
        assert [step.event_type for step in record.sequence] == list(record.event_types)
        assert set(record.event_types) == member_types
        assert len(record.sequence) == len(member_types)
        for step in record.sequence:
            first_of_type = min(
                (event for event in members if event.event_type == step.event_type),
                key=lambda event: (event.timestamp, event.event_id),
            )
            assert step.first_event_id == first_of_type.event_id
            assert step.first_seen == first_of_type.timestamp
        seen = [step.first_seen for step in record.sequence]
        assert seen == sorted(seen)

        # 1.8, 1.9: careful wording.
        assert incident.explanation.startswith(_SEQUENCE_PREFIX)
        assert _FORBIDDEN.search(incident.title) is None, incident.title
        assert _FORBIDDEN.search(incident.explanation) is None, incident.explanation

    for finding in built.findings:
        result = next(r for r in warnings if r.event_ids == finding.event_ids)
        members = [by_id[event_id] for event_id in result.event_ids]
        stamp = result.window_start.strftime(_STAMP_FORMAT)
        first = min(members, key=lambda event: (event.timestamp, event.event_id))
        present = {event.event_type.value for event in members}

        # 2.1, 2.3, 2.5: WARNING only, fixed text, no engine explanations, no "correlated".
        assert finding.severity == Severity.WARNING
        assert finding.label == "isolated signal, not escalated"
        assert finding.finding_id == f"FND-{first.event_id}-{stamp}"
        assert finding.explanation == _expected_isolated_text(result.sources, present)
        assert "correlated" not in finding.explanation.lower()
        assert _FORBIDDEN.search(finding.explanation) is None
        for sentence in result.explanations:
            assert sentence not in finding.explanation

    # 1.14: the order of the supplied events and alerts does not change the output.
    assert build_incidents(report, permuted, tuple(reversed(alerts))) == built
