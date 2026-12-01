"""Fixture counts, event linking, and deterministic scenario-shape tests."""

import json
from pathlib import Path

from core.event_schema import EventType, NormalizedEvent

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_COUNTS = {
    "normal_runtime.jsonl": 15,
    "cascading_failure.jsonl": 20,
    "isolated_anomaly.jsonl": 15,
}


def read_events(name: str) -> list[NormalizedEvent]:
    """Read and validate a committed JSONL scenario."""
    path = ROOT / "scenarios" / name
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [NormalizedEvent.model_validate(row) for row in rows]


def test_all_scenarios_have_expected_event_counts_and_unique_ids() -> None:
    """Each deterministic scenario has the documented record count and unique IDs."""
    for name, expected_count in SCENARIO_COUNTS.items():
        events = read_events(name)
        identifiers = [event.event_id for event in events]
        assert len(events) == expected_count
        assert len(identifiers) == len(set(identifiers))
        assert all(event.host_id and event.service_id and event.process_id for event in events)


def test_normal_runtime_contains_only_healthy_signal_ranges() -> None:
    """The normal fixture remains below the demonstration anomaly thresholds."""
    events = read_events("normal_runtime.jsonl")
    assert {event.event_type for event in events} == set(EventType)
    assert all(event.metrics["spawn_count"] <= 1 for event in events if event.event_type == EventType.PROCESS)
    assert all(event.metrics["connection_count"] <= 5 for event in events if event.event_type == EventType.NETWORK)
    assert all(event.metrics["consecutive_misses"] == 0 for event in events if event.event_type == EventType.HEARTBEAT)


def test_cascading_failure_has_ordered_cross_source_evidence_within_one_minute() -> None:
    """The cascade progresses process → network → heartbeat in under 60 seconds."""
    events = read_events("cascading_failure.jsonl")
    process_events = [event for event in events if event.event_type == EventType.PROCESS]
    network_events = [event for event in events if event.event_type == EventType.NETWORK]
    heartbeat_events = [event for event in events if event.event_type == EventType.HEARTBEAT]

    assert len(events) == 20
    assert process_events and network_events and heartbeat_events
    assert process_events[-1].timestamp < network_events[0].timestamp
    assert network_events[-1].timestamp < heartbeat_events[0].timestamp
    assert (events[-1].timestamp - events[0].timestamp).total_seconds() <= 60
    assert len({event.host_id for event in events}) == 1
    assert len({event.service_id for event in events}) == 1
    assert len({event.process_id for event in events}) == 1


def test_isolated_anomaly_has_exactly_one_network_spike_and_healthy_other_sources() -> None:
    """The isolated fixture presents one warning-worthy network sample only."""
    events = read_events("isolated_anomaly.jsonl")
    spikes = [
        event
        for event in events
        if event.event_type == EventType.NETWORK
        and event.metrics["connection_count"] >= 30
    ]
    assert len(events) == 15
    assert len(spikes) == 1
    assert all(
        event.metrics["spawn_count"] <= 1
        for event in events
        if event.event_type == EventType.PROCESS
    )
    assert all(
        event.metrics["consecutive_misses"] == 0
        for event in events
        if event.event_type == EventType.HEARTBEAT
    )


def test_scenario_event_times_are_utc_and_monotonic() -> None:
    """Committed fixture timestamps are explicit UTC and already ordered."""
    for name in SCENARIO_COUNTS:
        events = read_events(name)
        timestamps = [event.timestamp for event in events]
        assert all(timestamp.tzinfo is not None for timestamp in timestamps)
        assert timestamps == sorted(timestamps)
