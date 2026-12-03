"""Threshold boundary unit tests for the six default baseline rules."""

from datetime import datetime, timezone

import pytest

from core.baseline_detector import detect_drift
from core.event_schema import NormalizedEvent, Severity

# (rule_id, event_type, metric, unit, baseline, warning, critical) from the spec table.
RULES = [
    ("BL-PROC-CPU", "process", "cpu_pct", "percent", 15, 60, 85),
    ("BL-PROC-SPAWN", "process", "spawn_count", "processes per sample", 1, 5, 10),
    ("BL-NET-CONN", "network", "connection_count", "connections", 4, 20, 40),
    ("BL-NET-BYTES", "network", "bytes_out", "bytes per sample", 6000, 250000, 800000),
    ("BL-HB-LATENCY", "heartbeat", "latency_ms", "milliseconds", 50, 200, 1000),
    ("BL-HB-MISSES", "heartbeat", "consecutive_misses", "count", 0, 1, 3),
]
EPSILON = 0.01
TIMESTAMP = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)


def make_event(event_type: str, metric: str, value: float) -> NormalizedEvent:
    """Build one event carrying a single metric value."""
    return NormalizedEvent(
        event_id="evt-boundary-1",
        event_type=event_type,
        source="boundary-source",
        timestamp=TIMESTAMP,
        host_id="host-b",
        service_id="svc-b",
        process_id="proc-b",
        metrics={metric: value},
    )


def expected_score(value: float, baseline: float, critical: float) -> float:
    return max(0.0, (value - baseline) / (critical - baseline))


@pytest.mark.parametrize("rule_id,etype,metric,unit,baseline,warning,critical", RULES)
def test_just_below_warning_returns_no_alert(
    rule_id, etype, metric, unit, baseline, warning, critical
) -> None:
    assert detect_drift(make_event(etype, metric, warning - EPSILON)) == []


@pytest.mark.parametrize("rule_id,etype,metric,unit,baseline,warning,critical", RULES)
def test_at_warning_returns_warning_alert(
    rule_id, etype, metric, unit, baseline, warning, critical
) -> None:
    event = make_event(etype, metric, warning)
    alerts = detect_drift(event)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.severity == Severity.WARNING
    assert alert.deviation_score == pytest.approx(expected_score(warning, baseline, critical))
    _assert_propagation(alert, event, rule_id, metric, unit, warning, baseline)


@pytest.mark.parametrize("rule_id,etype,metric,unit,baseline,warning,critical", RULES)
def test_just_below_critical_is_warning(
    rule_id, etype, metric, unit, baseline, warning, critical
) -> None:
    value = critical - EPSILON
    event = make_event(etype, metric, value)
    alerts = detect_drift(event)
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.WARNING
    assert alerts[0].deviation_score == pytest.approx(expected_score(value, baseline, critical))
    assert alerts[0].deviation_score < 1.0
    _assert_propagation(alerts[0], event, rule_id, metric, unit, value, baseline)


@pytest.mark.parametrize("rule_id,etype,metric,unit,baseline,warning,critical", RULES)
def test_at_critical_is_critical_with_unit_score(
    rule_id, etype, metric, unit, baseline, warning, critical
) -> None:
    event = make_event(etype, metric, critical)
    alerts = detect_drift(event)
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.CRITICAL
    assert alerts[0].deviation_score == pytest.approx(1.0)
    _assert_propagation(alerts[0], event, rule_id, metric, unit, critical, baseline)


def _assert_propagation(alert, event, rule_id, metric, unit, observed, baseline) -> None:
    assert alert.rule_id == rule_id
    assert alert.observed_value == float(observed)
    assert alert.baseline_value == float(baseline)
    assert alert.source_type == event.event_type
    assert alert.event_ids == [event.event_id]
    assert alert.host_id == event.host_id
    assert alert.service_id == event.service_id
    assert alert.process_id == event.process_id
    assert metric in alert.description
    assert unit in alert.description
