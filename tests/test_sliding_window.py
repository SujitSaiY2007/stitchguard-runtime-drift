"""Unit tests for the event-time SlidingWindow."""

from datetime import datetime, timedelta, timezone

import pytest

from core.event_schema import NormalizedEvent
from core.sliding_window import SlidingWindow

T0 = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def ev(event_id: str, offset: float, **metrics: float) -> NormalizedEvent:
    """Build an event at T0 + offset seconds."""
    return NormalizedEvent(
        event_id=event_id,
        event_type="process",
        source="test",
        timestamp=T0 + timedelta(seconds=offset),
        host_id="h1",
        service_id="s1",
        process_id="p1",
        metrics=metrics or {"cpu": 1.0},
    )


def ids(window: SlidingWindow) -> list[str]:
    return [e.event_id for e in window.snapshot()]


def test_bounds_are_inclusive_at_watermark_and_minus_window() -> None:
    w = SlidingWindow()
    w.add(ev("lower", 0))
    w.add(ev("mark", 60))
    assert ids(w) == ["lower", "mark"]
    assert w.late_events == ()


def test_event_one_second_before_lower_bound_is_late() -> None:
    w = SlidingWindow()
    w.add(ev("mark", 60))
    w.add(ev("ok", 0))
    w.add(ev("late", -1))
    assert ids(w) == ["ok", "mark"]
    assert [e.event_id for e in w.late_events] == ["late"]


def test_out_of_order_insert_is_sorted_by_event_time() -> None:
    w = SlidingWindow()
    w.add(ev("c", 30))
    w.add(ev("a", 10))
    w.add(ev("b", 20))
    assert ids(w) == ["a", "b", "c"]


def test_eviction_on_watermark_advance() -> None:
    w = SlidingWindow()
    w.add(ev("a", 0))
    w.add(ev("b", 30))
    w.add(ev("c", 61))
    assert ids(w) == ["b", "c"]
    assert w.late_events == ()


def test_identical_duplicate_is_noop() -> None:
    w = SlidingWindow()
    w.add(ev("a", 0))
    snap = w.add(ev("a", 0))
    assert [e.event_id for e in snap] == ["a"]
    assert w.conflicts == ()
    assert w.late_events == ()


def test_conflicting_duplicate_keeps_first_and_records_conflict() -> None:
    w = SlidingWindow()
    w.add(ev("a", 0, cpu=1.0))
    w.add(ev("a", 0, cpu=9.0))
    assert w.snapshot()[0].metrics == {"cpu": 1.0}
    assert len(w.conflicts) == 1
    conflict = w.conflicts[0]
    assert conflict.event_id == "a"
    assert "metrics" in conflict.differing_fields
    assert conflict.rejected_position == 1


@pytest.mark.parametrize("seconds", [0, -1, -60])
def test_window_seconds_below_one_raises(seconds: int) -> None:
    with pytest.raises(ValueError):
        SlidingWindow(window_seconds=seconds)
