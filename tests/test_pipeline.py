"""Pipeline integration and replay-frame tests on the committed scenario fixtures."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.correlation_engine import CorrelationReport
from core.event_schema import ActionType, EventType, Severity
from core.pipeline import PipelineResult, analyse_events, export_incident, run_scenario
from core.policy_engine import ServiceState
from core.replay_engine import replay_jsonl
from tests.scenario_helpers import SCENARIO_DIR

SCENARIOS = ("normal_runtime", "cascading_failure", "isolated_anomaly")
CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
ISOLATED_FINDING_ID = "FND-isolated-net-03-20261201T100028Z"
HOST = "stitchguard-host-01"
SERVICE = "checkout-worker"


def _utc(hour: int, minute: int, second: int) -> datetime:
    return datetime(2026, 12, 1, hour, minute, second, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def results() -> dict[str, PipelineResult]:
    return {name: run_scenario(SCENARIO_DIR / f"{name}.jsonl") for name in SCENARIOS}


# --- Acceptance table -------------------------------------------------------


def test_normal_runtime_has_no_alerts_incidents_findings_or_recommendations(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.10."""
    result = results["normal_runtime"]
    assert result.source_name == "normal_runtime.jsonl"
    assert len(result.events) == 15
    assert result.issues == ()
    assert result.alerts == ()
    assert result.incidents == ()
    assert result.findings == ()
    assert result.recommendations == ()
    assert all(s.state == ServiceState.HEALTHY for s in result.initial_environment.services)


def test_cascading_failure_yields_one_critical_incident_with_three_actions(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.11."""
    result = results["cascading_failure"]
    assert len(result.events) == 20
    assert len(result.alerts) == 40
    assert result.findings == ()

    (record,) = result.incidents
    incident = record.incident
    assert incident.incident_id == CASCADE_INCIDENT_ID
    assert incident.severity == Severity.CRITICAL
    assert incident.start_time == _utc(10, 0, 0)
    assert incident.end_time == _utc(10, 0, 49)
    assert incident.evidence_event_ids == [event.event_id for event in result.events]
    assert len(incident.evidence_event_ids) == 20

    by_id = {event.event_id: event for event in result.events}
    evidence_types = {by_id[event_id].event_type for event_id in incident.evidence_event_ids}
    assert evidence_types == {EventType.PROCESS, EventType.NETWORK, EventType.HEARTBEAT}
    assert [step.event_type for step in record.sequence] == [
        EventType.PROCESS,
        EventType.NETWORK,
        EventType.HEARTBEAT,
    ]

    assert [action.action_type for action in result.recommendations] == [
        ActionType.PRESERVE_EVIDENCE,
        ActionType.PAUSE_INGESTION,
        ActionType.ISOLATE_SERVICE,
    ]
    assert {action.incident_id for action in result.recommendations} == {CASCADE_INCIDENT_ID}
    target = result.initial_environment.get(HOST, SERVICE)
    assert target is not None
    assert target.state == ServiceState.DEGRADED


def test_isolated_anomaly_yields_one_warning_finding_and_no_recommendations(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 2.7, 7.12."""
    result = results["isolated_anomaly"]
    assert len(result.events) == 15
    assert len(result.alerts) >= 1
    assert all(alert.event_ids == ["isolated-net-03"] for alert in result.alerts)
    assert result.incidents == ()
    assert result.recommendations == ()

    (finding,) = result.findings
    assert finding.finding_id == ISOLATED_FINDING_ID
    assert finding.severity == Severity.WARNING
    assert finding.event_ids == ("isolated-net-03",)
    with pytest.raises(LookupError, match=ISOLATED_FINDING_ID):
        result.recommendations_for(ISOLATED_FINDING_ID)
    assert all(s.state == ServiceState.HEALTHY for s in result.initial_environment.services)


# --- Degraded inputs --------------------------------------------------------


def test_missing_file_returns_a_file_level_issue_and_empty_results(tmp_path: Path) -> None:
    """Validates: Requirements 7.3."""
    result = run_scenario(tmp_path / "missing.jsonl")

    (issue,) = result.issues
    assert issue.line_number is None
    assert result.events == ()
    assert result.records_seen == 0
    assert result.alerts == ()
    assert result.report == CorrelationReport()
    assert result.incidents == ()
    assert result.findings == ()
    assert result.recommendations == ()
    assert result.initial_environment.services == ()
    frame = result.frame(5)
    assert (frame.cursor, frame.total, frame.replay_time) == (0, 0, None)


def test_malformed_line_and_bool_metric_stay_visible_and_valid_events_are_analysed(
    tmp_path: Path,
) -> None:
    """Validates: Requirements 7.4."""
    lines = (SCENARIO_DIR / "cascading_failure.jsonl").read_text(encoding="utf-8").splitlines()
    assert '"cpu_pct":82' in lines[2]
    lines[2] = lines[2].replace('"cpu_pct":82', '"cpu_pct":true')
    lines.insert(3, '{"event_id": "broken-line"')
    path = tmp_path / "cascade_degraded.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = run_scenario(path)

    assert result.records_seen == 21
    (issue,) = result.issues
    assert issue.line_number == 4
    assert len(result.events) == 20
    (invalid,) = result.report.invalid_events
    assert invalid.event_id == "cascade-proc-03"
    assert "bool" in invalid.reason

    assert all("cascade-proc-03" not in alert.event_ids for alert in result.alerts)
    assert len(result.alerts) == 38
    (record,) = result.incidents
    assert record.incident.incident_id == CASCADE_INCIDENT_ID
    assert record.incident.severity == Severity.CRITICAL
    assert "cascade-proc-03" not in record.incident.evidence_event_ids
    assert len(record.incident.evidence_event_ids) == 19
    assert len(result.recommendations) == 3


# --- Determinism and frames -------------------------------------------------


@pytest.mark.parametrize("name", SCENARIOS)
def test_repeated_runs_are_equal(name: str, results: dict[str, PipelineResult]) -> None:
    """Validates: Requirements 7.5."""
    again = run_scenario(SCENARIO_DIR / f"{name}.jsonl")
    assert again == results[name]
    assert again.frame(7) == results[name].frame(7)


def test_frame_cursor_is_clamped(results: dict[str, PipelineResult]) -> None:
    """Validates: Requirements 7.6."""
    result = results["cascading_failure"]
    low = result.frame(-3)
    assert (low.cursor, low.total, low.events) == (0, 20, ())
    assert low == result.frame(0)

    high = result.frame(99)
    assert (high.cursor, high.total) == (20, 20)
    assert high == result.frame(20)
    assert high.events == result.events


@pytest.mark.parametrize("name", SCENARIOS)
def test_frame_matches_a_fresh_analysis_of_the_prefix(
    name: str, results: dict[str, PipelineResult]
) -> None:
    """Validates: Requirements 7.6, 14.1, 14.2, 14.3."""
    result = results[name]
    for cursor in range(len(result.events) + 1):
        frame = result.frame(cursor)
        prefix = result.events[:cursor]
        fresh = analyse_events(
            prefix,
            source_name=result.source_name,
            records_seen=cursor,
            window_seconds=result.window_seconds,
        )
        assert frame.events == prefix
        assert frame.analysis == fresh
        assert frame.alerts == fresh.alerts
        assert frame.incidents == fresh.incidents
        assert frame.findings == fresh.findings
        assert frame.recommendations == fresh.recommendations
        assert frame.initial_environment == fresh.initial_environment
        assert frame.analysis.issues == ()
        assert frame.analysis.records_seen == cursor
        assert frame == result.frame(cursor)

        if cursor == 0:
            assert frame.replay_time is None
        else:
            assert frame.replay_time == max(event.timestamp for event in frame.events)
        timestamps = [event.timestamp for event in result.events]
        assert frame.time_span == (min(timestamps), max(timestamps))


def test_cascade_incident_and_isolated_finding_appear_on_their_last_event(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.6, 14.9, 14.10, 14.17."""
    cascade = results["cascading_failure"]
    assert cascade.frame(6).incidents == ()
    for cursor in range(7, 21):
        assert [r.incident.incident_id for r in cascade.frame(cursor).incidents] == [
            CASCADE_INCIDENT_ID
        ]
    assert cascade.frame(7).replay_time == _utc(10, 0, 17)

    isolated = results["isolated_anomaly"]
    assert isolated.frame(7).findings == ()
    assert isolated.frame(7).alerts == ()
    assert [f.finding_id for f in isolated.frame(8).findings] == [ISOLATED_FINDING_ID]
    assert isolated.frame(8).alerts == isolated.alerts


# --- Prefix analysis ----------------------------------------------------------


@pytest.mark.parametrize("name", SCENARIOS)
def test_analyse_events_on_replayed_events_equals_run_scenario(
    name: str, results: dict[str, PipelineResult]
) -> None:
    """Validates: Requirements 7.2, 14.1."""
    replay = replay_jsonl(SCENARIO_DIR / f"{name}.jsonl")
    analysed = analyse_events(
        replay.events,
        source_name=replay.source_name,
        issues=replay.issues,
        records_seen=replay.records_seen,
    )
    assert analysed == results[name]


def test_cascade_time_span_is_the_full_scenario_span_at_every_cursor(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.6, 14.2."""
    result = results["cascading_failure"]
    span = (_utc(10, 0, 0), _utc(10, 0, 49))
    assert result.frame(0).time_span == span
    assert result.frame(0).replay_time is None
    for cursor in range(1, 21):
        assert result.frame(cursor).time_span == span, cursor


def test_isolated_finding_appears_from_cursor_8_and_never_as_an_incident(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 14.17, 2.7."""
    result = results["isolated_anomaly"]
    assert len(result.events) == 15
    for cursor in range(16):
        frame = result.frame(cursor)
        expected = [ISOLATED_FINDING_ID] if cursor >= 8 else []
        assert [finding.finding_id for finding in frame.findings] == expected, cursor
        assert frame.incidents == (), cursor
        assert frame.recommendations == (), cursor


def test_normal_runtime_has_no_alerts_at_any_cursor(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.10, 14.1."""
    result = results["normal_runtime"]
    for cursor in range(len(result.events) + 1):
        frame = result.frame(cursor)
        assert frame.alerts == (), cursor
        assert frame.incidents == (), cursor
        assert frame.findings == (), cursor
        assert frame.sutures == (), cursor


def test_frame_recommendations_and_environment_come_from_the_prefix(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.6, 14.1, 14.9."""
    result = results["cascading_failure"]

    before = result.frame(6)
    assert before.recommendations == ()
    target = before.initial_environment.get(HOST, SERVICE)
    assert target is not None
    assert target.state == ServiceState.HEALTHY

    after = result.frame(7)
    assert [action.action_type for action in after.recommendations] == [
        ActionType.PRESERVE_EVIDENCE,
        ActionType.PAUSE_INGESTION,
    ]
    assert after.recommendations != result.recommendations
    assert {action.created_at for action in after.recommendations} == {_utc(10, 0, 17)}
    target = after.initial_environment.get(HOST, SERVICE)
    assert target is not None
    assert target.state == ServiceState.DEGRADED


# --- Sutures ----------------------------------------------------------------


def _suture_pairs(result: PipelineResult, cursor: int) -> list[tuple[str, str, float]]:
    return [
        (link.earlier_event_id, link.later_event_id, link.delta_seconds)
        for link in result.frame(cursor).sutures
    ]


def _severities(result: PipelineResult, cursor: int) -> list[Severity]:
    return [record.incident.severity for record in result.frame(cursor).incidents]


def test_cascade_sutures_appear_progressively_with_the_escalating_incident(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.7, 13.10, 14.9, 14.10."""
    result = results["cascading_failure"]
    first = ("cascade-proc-06", "cascade-net-01", 5.0)
    second = ("cascade-net-07", "cascade-hb-01", 4.0)

    assert _suture_pairs(result, 6) == []
    assert _severities(result, 6) == []
    assert _suture_pairs(result, 7) == [first]
    assert _severities(result, 7) == [Severity.HIGH]
    assert result.frame(7).sources == (EventType.PROCESS, EventType.NETWORK)
    assert _suture_pairs(result, 13) == [first]
    assert _severities(result, 13) == [Severity.HIGH]
    assert _suture_pairs(result, 14) == [first, second]
    assert _severities(result, 14) == [Severity.CRITICAL]
    assert _suture_pairs(result, 20) == [first, second]
    assert _severities(result, 20) == [Severity.CRITICAL]


@pytest.mark.parametrize("name", SCENARIOS)
def test_no_suture_joins_two_correlation_groups(
    name: str, results: dict[str, PipelineResult]
) -> None:
    """Validates: Requirements 7.7."""
    result = results[name]
    timestamp_of = {event.event_id: event.timestamp for event in result.events}

    for cursor in range(len(result.events) + 1):
        frame = result.frame(cursor)
        group_of = {
            event_id: group.group_id
            for group in frame.analysis.report.results
            for event_id in group.event_ids
        }
        revealed = {event.event_id for event in frame.events}
        for link in frame.sutures:
            assert {link.earlier_event_id, link.later_event_id} <= revealed
            assert group_of[link.earlier_event_id] == link.group_id
            assert group_of[link.later_event_id] == link.group_id
        order = [(timestamp_of[link.later_event_id], link.later_event_id) for link in frame.sutures]
        assert order == sorted(order)


# --- Alert levels and lookups -----------------------------------------------


def test_alert_level_reports_the_strongest_revealed_alert(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.6, 14.6."""
    cascade = results["cascading_failure"]
    full = cascade.frame(20)
    assert full.alert_level("cascade-proc-01") == "warning"
    assert full.alert_level("cascade-proc-03") == "warning"
    assert full.alert_level("cascade-hb-05") == "critical"
    assert full.alert_level("unknown-event") == "none"
    assert cascade.frame(2).alert_level("cascade-proc-03") == "none"
    assert cascade.frame(3).alert_level("cascade-proc-03") == "warning"
    assert cascade.frame(17).alert_level("cascade-hb-05") == "none"
    assert cascade.frame(18).alert_level("cascade-hb-05") == "critical"

    normal = results["normal_runtime"].frame(15)
    assert {normal.alert_level(event.event_id) for event in normal.events} == {"none"}
    assert results["isolated_anomaly"].frame(15).alert_level("isolated-net-03") == "critical"


def test_incident_and_recommendation_lookups(results: dict[str, PipelineResult]) -> None:
    """Validates: Requirements 7.8."""
    result = results["cascading_failure"]
    assert result.incident(CASCADE_INCIDENT_ID) is result.incidents[0]
    assert result.recommendations_for(CASCADE_INCIDENT_ID) == result.recommendations

    with pytest.raises(LookupError, match="INC-missing"):
        result.incident("INC-missing")
    with pytest.raises(LookupError, match="INC-missing"):
        result.recommendations_for("INC-missing")


# --- Export -----------------------------------------------------------------


def test_export_incident_is_byte_stable_sorted_json_with_audit_history(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 7.9."""
    result = results["cascading_failure"]
    action = result.recommendations[0].model_dump(mode="json")
    audit = [
        {"sequence": 1, "action": action, "before_state": None, "after_state": None},
        {
            "sequence": 2,
            "action": action,
            "before_state": {"services": [{"service_id": SERVICE, "state": "degraded"}]},
            "after_state": {"services": [{"service_id": SERVICE, "state": "degraded"}]},
        },
    ]

    text = export_incident(result, CASCADE_INCIDENT_ID, audit)
    assert text == export_incident(result, CASCADE_INCIDENT_ID, audit)

    payload = json.loads(text)
    assert json.dumps(payload, indent=2, sort_keys=True) == text
    assert payload["note"] == "correlated, not proven"
    assert payload["simulation_only"] is True
    assert payload["incident"]["incident_id"] == CASCADE_INCIDENT_ID
    assert payload["correlation"]["group_id"] == result.incidents[0].correlation.group_id
    assert [event["event_id"] for event in payload["evidence_events"]] == (
        result.incidents[0].incident.evidence_event_ids
    )
    assert len(payload["alerts"]) == len(result.incidents[0].alerts)
    assert [action["action_id"] for action in payload["recommendations"]] == [
        action.action_id for action in result.recommendations
    ]
    assert payload["audit_history"] == audit

    assert json.loads(export_incident(result, CASCADE_INCIDENT_ID))["audit_history"] == []
    with pytest.raises(LookupError, match="INC-missing"):
        export_incident(result, "INC-missing")
