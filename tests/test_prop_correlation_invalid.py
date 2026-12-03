"""Property test for invalid-event isolation in ``correlate_events``."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from config import DEFAULT_BASELINE_RULES
from core.correlation_engine import correlate_events
from core.event_schema import NormalizedEvent
from tests.strategies_drift import (
    event_sets,
    invalid_metric_values,
    mixed_value_events,
    numeric_values,
)


def _is_invalid(event: NormalizedEvent) -> bool:
    for rule in DEFAULT_BASELINE_RULES:
        if str(getattr(rule.event_type, "value", rule.event_type)) != str(
            getattr(event.event_type, "value", event.event_type)
        ):
            continue
        if rule.metric_name in event.metrics:
            raw = event.metrics[rule.metric_name]
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                return True
    return False


# Feature: drift-and-correlation-engine, Property 22
# **Validates: Requirements 3.15, 3.16, 3.18, 3.19, 7.17**
@settings(max_examples=50)
@given(
    events=event_sets(metric_values=st.one_of(numeric_values, invalid_metric_values)),
    only_invalid=st.booleans(),
)
def test_invalid_events_isolated_and_never_crash(events, only_invalid) -> None:
    ordered = list(events.values())
    if only_invalid:
        ordered = [e for e in ordered if _is_invalid(e)]
    invalid_ids = {e.event_id for e in ordered if _is_invalid(e)}
    valid = [e for e in ordered if e.event_id not in invalid_ids]

    report = correlate_events(ordered)
    baseline = correlate_events(valid)

    entries = [entry.event_id for entry in report.invalid_events]
    assert sorted(entries) == sorted(invalid_ids)
    assert len(entries) == len(set(entries))
    assert all(entry.reason for entry in report.invalid_events)

    assert not invalid_ids & set(report.late_events)
    for result in report.results:
        assert not invalid_ids & set(result.event_ids)
        assert not invalid_ids & set(result.alert_ids)

    assert report.results == baseline.results
    assert report.late_events == baseline.late_events
    assert report.conflicts == baseline.conflicts
    assert baseline.invalid_events == ()

    if ordered and len(invalid_ids) == len(ordered):
        assert report.results == ()


# Feature: drift-and-correlation-engine, Property 22
# **Validates: Requirements 3.15, 3.16, 3.18, 3.19, 7.17**
@settings(max_examples=50)
@given(events=st.lists(mixed_value_events(), max_size=8, unique_by=lambda e: e.event_id))
def test_mixed_events_never_raise(events) -> None:
    report = correlate_events(events)
    assert {e.event_id for e in report.invalid_events} == {
        e.event_id for e in events if _is_invalid(e)
    }
