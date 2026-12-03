"""Property test for prefix replay frames (incident-autopsy-and-safe-response).

A Replay_Frame at cursor ``k`` must show exactly what a fresh analysis of the
first ``k`` events shows, as if the file ended there. The expected values are
recomputed here from ``analyse_events`` on the prefix and from the event
timestamps, not read from the frame under test.
"""

from __future__ import annotations

from datetime import timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from config import DEFAULT_BASELINE_RULES
from core.event_schema import EventType, NormalizedEvent
from core.pipeline import analyse_events
from tests.strategies_drift import (
    BASE_TIME,
    MAX_EVENTS,
    event_types,
    hosts,
    numeric_values,
    processes,
    services,
    sources,
)

# One and a half 60 s correlation windows: groups grow, split and change
# severity as the cursor moves.
MAX_OFFSET_MILLISECONDS = 90_000
SOURCE_NAME = "prop"

_RULES_BY_TYPE = {
    event_type: tuple(
        rule for rule in DEFAULT_BASELINE_RULES if rule.event_type == event_type.value
    )
    for event_type in EventType
}


@st.composite
def _metric_maps(draw: st.DrawFn, event_type: EventType) -> dict[str, int | float]:
    """Draw 1..2 rule metrics for the type, often at or above a threshold."""
    rules = draw(
        st.lists(
            st.sampled_from(_RULES_BY_TYPE[event_type]),
            min_size=1,
            max_size=2,
            unique_by=lambda rule: rule.rule_id,
        )
    )
    return {
        rule.metric_name: draw(
            st.one_of(
                st.sampled_from(
                    [rule.baseline_value, rule.warning_threshold, rule.critical_threshold]
                ),
                numeric_values,
            )
        )
        for rule in rules
    }


@st.composite
def _event_sequences(draw: st.DrawFn) -> tuple[NormalizedEvent, ...]:
    """Draw 0..MAX_EVENTS unique-ID events in arbitrary file order.

    Timestamps are not sorted, so prefixes are not time prefixes. Services and
    processes come from the shared three-value strategies; hosts and sources
    from a small per-sequence pool so that one-, two- and three-source groups
    occur. Identifiers ("evt-N", "host-a", "svc-1", "proc-1", "src-network")
    cannot form Forbidden_Wording or "correlated".
    """
    count = draw(st.integers(min_value=0, max_value=MAX_EVENTS))
    host_pool = draw(st.lists(hosts, min_size=1, max_size=2, unique=True))
    source_pool = draw(st.lists(sources, min_size=1, max_size=3, unique=True))
    events: list[NormalizedEvent] = []
    for index in range(count):
        event_type = draw(event_types)
        offset = draw(st.integers(min_value=0, max_value=MAX_OFFSET_MILLISECONDS))
        events.append(
            NormalizedEvent(
                event_id=f"evt-{index}",
                event_type=event_type,
                source=draw(st.sampled_from(source_pool)),
                timestamp=BASE_TIME + timedelta(milliseconds=offset),
                host_id=draw(st.sampled_from(host_pool)),
                service_id=draw(services),
                process_id=draw(processes),
                metrics=draw(_metric_maps(event_type)),
                attributes={},
            )
        )
    return tuple(events)


# Feature: incident-autopsy-and-safe-response, Property 5: A replay frame equals
# a fresh analysis of the revealed prefix
@settings(max_examples=50)
@given(events=_event_sequences())
def test_replay_frame_equals_fresh_analysis_of_revealed_prefix(
    events: tuple[NormalizedEvent, ...],
) -> None:
    """**Validates: Requirements 7.6, 7.7, 14.1, 14.2, 14.3, 13.13**"""
    full = analyse_events(events, source_name=SOURCE_NAME)
    expected_span = (
        (min(e.timestamp for e in events), max(e.timestamp for e in events)) if events else None
    )

    for k in range(len(events) + 1):
        prefix = events[:k]
        fresh = analyse_events(prefix, source_name=SOURCE_NAME)
        frame = full.frame(k)

        # 7.6, 14.1: revealed events and the Prefix_Result.
        assert frame.cursor == k
        assert frame.total == len(events)
        assert frame.events == prefix
        assert frame.alerts == fresh.alerts
        assert frame.incidents == fresh.incidents
        assert frame.findings == fresh.findings
        assert frame.analysis == fresh
        assert frame.recommendations == fresh.recommendations
        assert frame.initial_environment == fresh.initial_environment

        # 7.7: every cross-lane link of the prefix records, ordered by the later event.
        timestamps = {event.event_id: event.timestamp for event in prefix}
        expected_sutures = sorted(
            (
                link
                for owner in (*fresh.incidents, *fresh.findings)
                for link in owner.cross_lane_links
            ),
            key=lambda link: (
                timestamps[link.later_event_id],
                link.later_event_id,
                link.group_id,
                link.earlier_event_id,
            ),
        )
        assert list(frame.sutures) == expected_sutures

        # Replay_Time from the prefix; 14.2: only the time span uses later events.
        assert frame.replay_time == (max(timestamps.values()) if prefix else None)
        assert frame.time_span == expected_span

        # 14.3: pure and repeatable.
        assert full.frame(k) == frame

    # 7.6: the cursor is clamped to 0..len(events).
    assert full.frame(-1) == full.frame(0)
    assert full.frame(len(events) + 1) == full.frame(len(events))
