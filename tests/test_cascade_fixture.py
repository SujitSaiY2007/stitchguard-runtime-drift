"""Facts about the tuned Cascade_Fixture (scenarios/cascading_failure.jsonl).

Process and network events must raise WARNING alerts only, so that the cascade
escalates from an isolated signal to HIGH and then CRITICAL during replay.
"""

from __future__ import annotations

from collections import Counter

import pytest

from config import DEFAULT_BASELINE_RULES
from core.baseline_detector import detect_drift
from core.event_schema import ActionType, EventType, NormalizedEvent, Severity
from core.pipeline import PipelineResult, run_scenario
from tests.scenario_helpers import SCENARIO_DIR, load_scenario

CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
CASCADE_FINDING_ID = "FND-cascade-proc-01-20261201T100000Z"
HIGH_ACTIONS = (ActionType.PRESERVE_EVIDENCE, ActionType.PAUSE_INGESTION)
CRITICAL_ACTIONS = (*HIGH_ACTIONS, ActionType.ISOLATE_SERVICE)


def _expected_frame(
    cursor: int,
) -> tuple[list[str], list[tuple[str, Severity]], tuple[ActionType, ...]]:
    """Escalation table from the design: (finding IDs, incidents, action types)."""
    if cursor == 0:
        return [], [], ()
    if cursor <= 6:
        return [CASCADE_FINDING_ID], [], ()
    if cursor <= 13:
        return [], [(CASCADE_INCIDENT_ID, Severity.HIGH)], HIGH_ACTIONS
    return [], [(CASCADE_INCIDENT_ID, Severity.CRITICAL)], CRITICAL_ACTIONS

TUNED_METRICS: dict[str, dict[str, float]] = {
    "cascade-proc-01": {"spawn_count": 8, "cpu_pct": 78},
    "cascade-proc-02": {"spawn_count": 9, "cpu_pct": 84},
    "cascade-proc-03": {"spawn_count": 9, "cpu_pct": 82},
    "cascade-proc-04": {"spawn_count": 9, "cpu_pct": 84},
    "cascade-proc-05": {"spawn_count": 8, "cpu_pct": 80},
    "cascade-proc-06": {"spawn_count": 9, "cpu_pct": 83},
    "cascade-net-01": {"connection_count": 24, "bytes_out": 420000},
    "cascade-net-02": {"connection_count": 27, "bytes_out": 510000},
    "cascade-net-03": {"connection_count": 31, "bytes_out": 620000},
    "cascade-net-04": {"connection_count": 34, "bytes_out": 680000},
    "cascade-net-05": {"connection_count": 36, "bytes_out": 695000},
    "cascade-net-06": {"connection_count": 37, "bytes_out": 705000},
    "cascade-net-07": {"connection_count": 38, "bytes_out": 710000},
}

# Heartbeat values before the tuning pass; they must not change.
PRE_TUNING_HEARTBEAT_METRICS: dict[str, dict[str, float]] = {
    "cascade-hb-01": {"latency_ms": 280, "consecutive_misses": 1},
    "cascade-hb-02": {"latency_ms": 450, "consecutive_misses": 1},
    "cascade-hb-03": {"latency_ms": 720, "consecutive_misses": 1},
    "cascade-hb-04": {"latency_ms": 980, "consecutive_misses": 2},
    "cascade-hb-05": {"latency_ms": 1250, "consecutive_misses": 2},
    "cascade-hb-06": {"latency_ms": 1480, "consecutive_misses": 3},
    "cascade-hb-07": {"latency_ms": 1630, "consecutive_misses": 3},
}

CRITICAL_EVENT_IDS = {"cascade-hb-05", "cascade-hb-06", "cascade-hb-07"}


@pytest.fixture(scope="module")
def events() -> list[NormalizedEvent]:
    return load_scenario("cascading_failure")


def _process_and_network(events: list[NormalizedEvent]) -> list[NormalizedEvent]:
    return [e for e in events if e.event_type in (EventType.PROCESS, EventType.NETWORK)]


def test_tuned_metric_values_match_the_design_table(events: list[NormalizedEvent]) -> None:
    """Validates: Requirements 14.6."""
    actual = {e.event_id: dict(e.metrics) for e in _process_and_network(events)}
    assert actual == TUNED_METRICS


def test_tuned_values_lie_in_the_warning_only_ranges(events: list[NormalizedEvent]) -> None:
    """Validates: Requirements 14.6."""
    rules = {
        (rule.event_type, rule.metric_name): rule for rule in DEFAULT_BASELINE_RULES
    }
    checked = 0
    for event in _process_and_network(events):
        for metric, value in event.metrics.items():
            rule = rules[(event.event_type.value, metric)]
            assert rule.warning_threshold <= value < rule.critical_threshold, (
                f"{event.event_id} {metric}={value} outside "
                f"[{rule.warning_threshold}, {rule.critical_threshold})"
            )
            checked += 1
    assert checked == 26


def test_every_process_and_network_event_raises_two_warning_alerts(
    events: list[NormalizedEvent],
) -> None:
    """Validates: Requirements 14.6, 13.14."""
    for event in _process_and_network(events):
        alerts = detect_drift(event)
        assert len(alerts) == 2, event.event_id
        assert {alert.severity for alert in alerts} == {Severity.WARNING}, event.event_id


def test_full_run_has_35_warning_and_5_critical_alerts_on_late_heartbeats() -> None:
    """Validates: Requirements 7.11, 13.14."""
    result = run_scenario(SCENARIO_DIR / "cascading_failure.jsonl")
    assert len(result.alerts) == 40
    assert Counter(alert.severity for alert in result.alerts) == {
        Severity.WARNING: 35,
        Severity.CRITICAL: 5,
    }
    critical = [alert for alert in result.alerts if alert.severity == Severity.CRITICAL]
    assert {event_id for alert in critical for event_id in alert.event_ids} == CRITICAL_EVENT_IDS
    assert {alert.source_type for alert in critical} == {EventType.HEARTBEAT}

    per_event = Counter(event_id for alert in result.alerts for event_id in alert.event_ids)
    assert set(per_event.values()) == {2}
    assert len(per_event) == 20


def test_heartbeat_metric_values_are_unchanged(events: list[NormalizedEvent]) -> None:
    """Validates: Requirements 14.7, 13.14."""
    actual = {
        e.event_id: dict(e.metrics) for e in events if e.event_type == EventType.HEARTBEAT
    }
    assert actual == PRE_TUNING_HEARTBEAT_METRICS


def test_event_ids_and_file_order_are_unchanged(events: list[NormalizedEvent]) -> None:
    """Validates: Requirements 14.7."""
    expected = (
        [f"cascade-proc-0{i}" for i in range(1, 7)]
        + [f"cascade-net-0{i}" for i in range(1, 8)]
        + [f"cascade-hb-0{i}" for i in range(1, 8)]
    )
    assert [e.event_id for e in events] == expected


# --- Escalation by cursor ---------------------------------------------------


@pytest.fixture(scope="module")
def cascade() -> PipelineResult:
    return run_scenario(SCENARIO_DIR / "cascading_failure.jsonl")


@pytest.mark.parametrize("cursor", range(21))
def test_escalation_table_holds_at_every_cursor(cascade: PipelineResult, cursor: int) -> None:
    """Validates: Requirements 13.14, 14.8, 14.9, 14.10."""
    frame = cascade.frame(cursor)
    finding_ids, incidents, action_types = _expected_frame(cursor)

    assert [finding.finding_id for finding in frame.findings] == finding_ids
    for finding in frame.findings:
        assert finding.severity == Severity.WARNING
        assert finding.event_types == (EventType.PROCESS,)
    assert [
        (record.incident.incident_id, record.incident.severity) for record in frame.incidents
    ] == incidents
    assert tuple(action.action_type for action in frame.recommendations) == action_types
    if incidents:
        assert frame.recommendations_for(CASCADE_INCIDENT_ID) == frame.recommendations


def test_action_ids_are_stable_across_escalation(cascade: PipelineResult) -> None:
    """Validates: Requirements 14.9, 14.10, 14.14."""
    high_ids = {
        action.action_type: action.action_id for action in cascade.frame(7).recommendations
    }
    assert high_ids == {
        action_type: f"ACT-{CASCADE_INCIDENT_ID}-{action_type.value}"
        for action_type in HIGH_ACTIONS
    }
    for cursor in range(7, 21):
        ids = {
            action.action_type: action.action_id
            for action in cascade.frame(cursor).recommendations
        }
        assert {t: ids[t] for t in HIGH_ACTIONS} == high_ids, cursor
        if cursor >= 14:
            assert ids[ActionType.ISOLATE_SERVICE] == (
                f"ACT-{CASCADE_INCIDENT_ID}-{ActionType.ISOLATE_SERVICE.value}"
            )
