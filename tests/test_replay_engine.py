"""Tests for deterministic JSONL replay and normalization."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from config import SCENARIO_FILES
from core.event_normalizer import normalize_event
from core.replay_engine import replay_jsonl


def _valid_event() -> dict[str, object]:
    return {
        "event_id": "test-event-001",
        "event_type": "process",
        "source": "unit-test",
        "timestamp": "2026-12-01T10:00:00Z",
        "host_id": "host-test-01",
        "service_id": "service-test-01",
        "process_id": "process-test-01",
        "metrics": {"cpu_pct": 18.5},
        "attributes": {"fixture": "unit-test"},
    }


@pytest.mark.parametrize(
    ("scenario_name", "expected_count"),
    [
        ("Normal Runtime", 15),
        ("Cascading Failure", 20),
        ("Isolated Anomaly", 15),
    ],
)
def test_scenarios_replay_with_expected_counts(
    scenario_name: str,
    expected_count: int,
) -> None:
    """All committed synthetic scenarios validate through the replay path."""
    result = replay_jsonl(SCENARIO_FILES[scenario_name])
    assert result.is_clean
    assert result.records_seen == expected_count
    assert len(result.events) == expected_count


def test_replaying_same_fixture_is_deterministic() -> None:
    """Repeated reads preserve the same event IDs, order, and serialized values."""
    path = SCENARIO_FILES["Cascading Failure"]
    first = replay_jsonl(path)
    second = replay_jsonl(path)

    assert [event.model_dump(mode="json") for event in first.events] == [
        event.model_dump(mode="json") for event in second.events
    ]


def test_replay_reports_malformed_and_invalid_lines_without_losing_later_rows(
    tmp_path: Path,
) -> None:
    """Bad rows include line context while later valid rows remain available."""
    valid = json.dumps(_valid_event())
    missing_process = json.dumps(
        {key: value for key, value in _valid_event().items() if key != "process_id"}
    )
    path = tmp_path / "mixed.jsonl"
    path.write_text(
        "\n".join([valid, "{malformed-json", "[]", missing_process, valid]) + "\n",
        encoding="utf-8",
    )

    result = replay_jsonl(path)

    assert result.records_seen == 5
    assert len(result.events) == 2
    assert [issue.line_number for issue in result.issues] == [2, 3, 4]
    assert "Invalid JSON" in result.issues[0].message
    assert "must be an object" in result.issues[1].message
    assert "process_id" in result.issues[2].message


def test_replay_missing_file_returns_actionable_file_issue(tmp_path: Path) -> None:
    """A missing fixture is reported as a file-level issue, not an app crash."""
    result = replay_jsonl(tmp_path / "missing.jsonl")

    assert result.events == ()
    assert result.records_seen == 0
    assert len(result.issues) == 1
    assert result.issues[0].line_number is None
    assert "missing.jsonl" in result.issues[0].message


def test_normalizer_rejects_missing_entity_mapping() -> None:
    """The normalizer never invents mandatory host/service/process relationships."""
    payload = _valid_event()
    payload.pop("host_id")
    with pytest.raises(ValidationError):
        normalize_event(payload)
