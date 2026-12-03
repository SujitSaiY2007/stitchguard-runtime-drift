"""Property tests for correlation grouping (drift-and-correlation-engine)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from core.correlation_engine import correlate_events
from core.event_schema import DriftAlert, Severity
from tests.strategies_drift import event_sets, numeric_values, invalid_metric_values


# Feature: drift-and-correlation-engine, Property 15
# Validates: Requirements 3.1, 3.12, 3.14, 7.8, 7.18
@settings(max_examples=50)
@given(
    events=event_sets(metric_values=st.one_of(numeric_values, invalid_metric_values)),
    dup_indexes=st.lists(st.integers(min_value=0, max_value=11), max_size=6),
    data=st.data(),
)
def test_correlation_permutation_invariance(events, dup_indexes, data):
    """Every permutation of an event set (with identical duplicates) gives the same report."""
    base = list(events.values())
    if base:
        base += [base[i % len(base)] for i in dup_indexes]
    permuted = data.draw(st.permutations(base))

    assert correlate_events(permuted) == correlate_events(base)


# Feature: drift-and-correlation-engine, Property 16
# Validates: Requirements 3.2, 3.5, 7.7
@settings(max_examples=50)
@given(
    events=event_sets(max_size=12),
    severity=st.sampled_from([Severity.WARNING, Severity.CRITICAL]),
    window_seconds=st.integers(min_value=1, max_value=1000),
)
def test_mismatched_hosts_never_share_a_result(events, severity, window_seconds):
    """Alerting events with different host_id values never land in one result."""
    by_id = dict(events)
    alerts = [
        DriftAlert(
            alert_id=f"BL-x:{event.event_id}",
            rule_id="BL-x",
            title="BL-x",
            description="Generated alert.",
            severity=severity,
            source_type=event.event_type,
            observed_value=1.0,
            baseline_value=0.0,
            deviation_score=1.0,
            event_ids=[event.event_id],
            created_at=event.timestamp,
            host_id=event.host_id,
            service_id=event.service_id,
            process_id=event.process_id,
        )
        for event in by_id.values()
    ]

    report = correlate_events(
        list(by_id.values()), alerts, window_seconds=window_seconds
    )

    for result in report.results:
        hosts_in_result = {by_id[event_id].host_id for event_id in result.event_ids}
        assert len(hosts_in_result) == 1
        assert result.shared_keys_mapping()["host_id"] in hosts_in_result


# Feature: drift-and-correlation-engine, Property 18
# Validates: Requirements 3.3, 3.4
@settings(max_examples=50)
@given(
    events=event_sets(max_size=12),
    severity=st.sampled_from([Severity.WARNING, Severity.CRITICAL]),
    window_seconds=st.integers(min_value=1, max_value=1000),
)
def test_group_span_never_exceeds_window(events, severity, window_seconds):
    """Every result spans at most window_seconds between its first and last event."""
    by_id = dict(events)
    alerts = [
        DriftAlert(
            alert_id=f"BL-x:{event.event_id}",
            rule_id="BL-x",
            title="BL-x",
            description="Generated alert.",
            severity=severity,
            source_type=event.event_type,
            observed_value=1.0,
            baseline_value=0.0,
            deviation_score=1.0,
            event_ids=[event.event_id],
            created_at=event.timestamp,
            host_id=event.host_id,
            service_id=event.service_id,
            process_id=event.process_id,
        )
        for event in by_id.values()
    ]

    report = correlate_events(
        list(by_id.values()), alerts, window_seconds=window_seconds
    )

    for result in report.results:
        span = (result.window_end - result.window_start).total_seconds()
        assert span <= window_seconds
        assert result.window_seconds == window_seconds
