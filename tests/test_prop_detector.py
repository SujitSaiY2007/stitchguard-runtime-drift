"""Property tests for baseline drift detection."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from core.baseline_detector import detect_drift
from core.event_schema import EventType, NormalizedEvent, Severity
from tests.strategies_drift import (
    BASE_TIME,
    baseline_rules,
    numeric_values,
)


@st.composite
def rule_and_value(draw):
    """Draw a rule and a numeric value, biased toward the threshold boundaries."""
    rule = draw(baseline_rules())
    near = st.sampled_from(
        [
            rule.baseline_value,
            rule.warning_threshold,
            rule.critical_threshold,
            rule.warning_threshold - 0.5,
            rule.warning_threshold + 0.5,
            rule.critical_threshold - 0.5,
            rule.critical_threshold + 0.5,
        ]
    )
    value = draw(st.one_of(numeric_values, near, st.integers(0, 3000)))
    return rule, value


# Feature: drift-and-correlation-engine, Property 2
# **Validates: Requirements 1.7, 1.8, 1.9**
@settings(max_examples=50)
@given(rule_and_value())
def test_threshold_banding_determines_alert_presence_and_severity(case):
    rule, value = case
    event = NormalizedEvent(
        event_id="evt-1",
        event_type=EventType(rule.event_type),
        source="src-process",
        timestamp=BASE_TIME,
        host_id="host-a",
        service_id="svc-1",
        process_id="proc-1",
        metrics={rule.metric_name: value},
        attributes={},
    )

    alerts = detect_drift(event, (rule,))
    matching = [alert for alert in alerts if alert.rule_id == rule.rule_id]

    if value < rule.warning_threshold:
        assert matching == []
    elif value < rule.critical_threshold:
        assert len(matching) == 1
        assert matching[0].severity == Severity.WARNING
    else:
        assert len(matching) == 1
        assert matching[0].severity == Severity.CRITICAL
    assert len(alerts) == len(matching)
