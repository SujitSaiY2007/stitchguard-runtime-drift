"""Property tests for SlidingWindow and correlation duplicate handling."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from core.correlation_engine import correlate_events
from core.sliding_window import SlidingWindow
from tests.strategies_drift import event_sets, normalized_events


# Feature: drift-and-correlation-engine, Property 11
@settings(max_examples=50)
@given(
    events=event_sets(max_size=8),
    duplicate=normalized_events(event_id="evt-dup"),
    repeats=st.integers(min_value=1, max_value=5),
    window_seconds=st.integers(min_value=1, max_value=120),
)
def test_duplicate_identical_payload_is_idempotent(
    events, duplicate, repeats, window_seconds
):
    """**Validates: Requirements 2.7, 3.9, 7.5**"""
    base = list(events.values())

    once = SlidingWindow(window_seconds)
    for event in base:
        once.add(event)
    once.add(duplicate)
    snapshot_once = once.snapshot()

    many = SlidingWindow(window_seconds)
    for event in base:
        many.add(event)
    many.add(duplicate)
    for _ in range(repeats):
        many.add(duplicate)

    assert many.snapshot() == snapshot_once
    assert many.conflicts == once.conflicts

    report_once = correlate_events([*base, duplicate])
    report_many = correlate_events([*base, duplicate] + [duplicate] * repeats)
    assert [r.event_ids for r in report_many.results] == [
        r.event_ids for r in report_once.results
    ]
