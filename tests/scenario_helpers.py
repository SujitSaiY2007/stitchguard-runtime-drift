"""Fixture-loading helpers that go through the replay adapter and normalizer."""

from pathlib import Path

from adapters.replay_adapter import iter_jsonl
from core.event_normalizer import normalize_event
from core.event_schema import NormalizedEvent

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"

SCENARIO_COUNTS = {
    "normal_runtime": 15,
    "cascading_failure": 20,
    "isolated_anomaly": 15,
}


def load_scenario(name: str) -> list[NormalizedEvent]:
    """Load a scenario by name (with or without .jsonl) in file order.

    Raises AssertionError if any line is malformed.
    """
    stem = name.removesuffix(".jsonl")
    path = SCENARIO_DIR / f"{stem}.jsonl"
    events: list[NormalizedEvent] = []
    for line in iter_jsonl(path):
        assert line.payload is not None, f"{path.name}:{line.line_number}: {line.error}"
        events.append(normalize_event(line.payload))
    return events


def load_all_scenarios() -> dict[str, list[NormalizedEvent]]:
    """Load every committed scenario keyed by stem name."""
    return {name: load_scenario(name) for name in SCENARIO_COUNTS}
