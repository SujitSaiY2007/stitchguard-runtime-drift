"""Results must depend on event data only, never on fixture names or scenario_id."""

import shutil
from pathlib import Path

import pytest

from adapters.replay_adapter import iter_jsonl
from core.baseline_detector import detect_drift
from core.correlation_engine import correlate_events
from core.event_normalizer import normalize_event
from core.event_schema import NormalizedEvent
from tests.scenario_helpers import SCENARIO_COUNTS, SCENARIO_DIR, load_scenario


def _analyze(events: list[NormalizedEvent]) -> tuple[list[object], object]:
    alerts = [a.model_dump(mode="json") for e in events for a in detect_drift(e)]
    report = correlate_events(events).model_dump(mode="json")
    return alerts, report


def _relabel(events: list[NormalizedEvent], value: object) -> list[NormalizedEvent]:
    return [
        e.model_copy(update={"attributes": {**e.attributes, "scenario_id": value}})
        for e in events
    ]


def _load_path(path: Path) -> list[NormalizedEvent]:
    events = []
    for line in iter_jsonl(path):
        assert line.payload is not None
        events.append(normalize_event(line.payload))
    return events


@pytest.mark.parametrize("name", sorted(SCENARIO_COUNTS))
def test_renamed_fixture_file_gives_same_results(name: str, tmp_path: Path) -> None:
    original = load_scenario(name)
    renamed = tmp_path / "totally_unrelated_name.jsonl"
    shutil.copyfile(SCENARIO_DIR / f"{name}.jsonl", renamed)
    assert _analyze(_load_path(renamed)) == _analyze(original)


@pytest.mark.parametrize("name", sorted(SCENARIO_COUNTS))
@pytest.mark.parametrize("new_id", ["other_scenario", "normal_runtime", "", "x" * 40])
def test_changed_scenario_id_gives_same_results(name: str, new_id: str) -> None:
    original = load_scenario(name)
    assert _analyze(_relabel(original, new_id)) == _analyze(original)


@pytest.mark.parametrize("name", sorted(SCENARIO_COUNTS))
def test_removed_scenario_id_gives_same_results(name: str) -> None:
    original = load_scenario(name)
    stripped = [
        e.model_copy(
            update={
                "attributes": {
                    k: v for k, v in e.attributes.items() if k != "scenario_id"
                }
            }
        )
        for e in original
    ]
    assert _analyze(stripped) == _analyze(original)
