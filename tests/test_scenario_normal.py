"""Fixture integration test for the normal_runtime scenario.

**Validates: Requirements 7.1**
"""

from core.baseline_detector import detect_drift
from core.correlation_engine import correlate_events
from tests.scenario_helpers import SCENARIO_COUNTS, load_scenario


def test_normal_runtime_produces_no_alerts_and_no_correlations():
    events = load_scenario("normal_runtime")
    assert len(events) == SCENARIO_COUNTS["normal_runtime"]

    alerts = [alert for event in events for alert in detect_drift(event)]
    assert alerts == []

    report = correlate_events(events)
    assert report.results == ()
    assert report.invalid_events == ()
