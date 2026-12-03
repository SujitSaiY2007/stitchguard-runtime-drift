"""Isolated anomaly scenario: one noisy network sensor must stay at WARNING."""

from core.baseline_detector import detect_drift
from core.correlation_engine import correlate_events
from core.event_schema import EventType, Severity
from tests.scenario_helpers import load_scenario

ANOMALOUS_EVENT_ID = "isolated-net-03"


def _alerts():
    return [a for e in load_scenario("isolated_anomaly") for a in detect_drift(e)]


def test_network_alerts_only_for_isolated_net_03():
    """Validates: Requirements 7.2"""
    network_alerts = [a for a in _alerts() if a.source_type == EventType.NETWORK]
    assert network_alerts
    assert {eid for a in network_alerts for eid in a.event_ids} == {ANOMALOUS_EVENT_ID}


def test_all_results_warning_and_no_high_or_critical_group():
    """Validates: Requirements 7.2"""
    report = correlate_events(load_scenario("isolated_anomaly"))
    assert report.results
    assert all(r.severity == Severity.WARNING for r in report.results)
    assert not any(
        r.severity in (Severity.HIGH, Severity.CRITICAL) for r in report.results
    )
    assert not report.conflicts and not report.invalid_events
