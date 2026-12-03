"""Playbook labels, audit-history columns and the incident export.

The helpers run without a Streamlit script: session state is a plain dict and
storage is a real in-memory ``SQLiteStorage``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

import ui.playbook_panel as playbook
from config import SCENARIO_FILES
from core.event_schema import ActionStatus, ActionType, Severity
from core.incident_builder import contains_forbidden_wording
from core.pipeline import PipelineResult, run_scenario
from database.storage import SQLiteStorage
from ui.playbook_panel import (
    ACTION_BUTTON_COLUMNS,
    APPROVE_HELP,
    APPROVE_LABEL,
    AUDIT_COLUMNS,
    PLAYBOOK_ERROR_KEY,
    REJECT_HELP,
    SIMULATION_ONLY,
    audit_rows,
    handle_approve,
    incident_export,
)
from ui.replay_controls import ensure_state

INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
EXPECTED_COLUMNS = (
    "Sequence",
    "Status",
    "Action ID",
    "Action type",
    "Actor",
    "Executed at (UTC)",
    "Outcome",
)
OVERCLAIM = re.compile(r"\b(contained|terminated|blocked|killed)\b", re.IGNORECASE)


def _clock() -> datetime:
    return datetime(2026, 12, 2, 9, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def cascade() -> PipelineResult:
    return run_scenario(SCENARIO_FILES["Cascading Failure"])


@pytest.fixture
def storage() -> Iterator[SQLiteStorage]:
    with SQLiteStorage(":memory:") as store:
        store.initialize()
        yield store


def _approve_preserve_evidence_at(
    cursor: int, cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    state: dict[str, Any] = {}
    ensure_state("Cascading Failure", cascade, state)
    frame = cascade.frame(cursor)
    action = next(
        a
        for a in frame.recommendations_for(INCIDENT_ID)
        if a.action_type == ActionType.PRESERVE_EVIDENCE
    )
    record = handle_approve(state, frame=frame, action=action, storage=storage, clock=_clock)
    assert record is not None, state.get(PLAYBOOK_ERROR_KEY)


def test_approve_label_and_help_name_simulation_only() -> None:
    """Validates: Requirements 5.5, 11.2, 13.15."""
    assert APPROVE_LABEL == "Approve & simulate"
    assert SIMULATION_ONLY in APPROVE_HELP
    assert SIMULATION_ONLY in REJECT_HELP
    # The approve column is the wider one, so the label is not squeezed.
    assert ACTION_BUTTON_COLUMNS[0] > ACTION_BUTTON_COLUMNS[1]


def test_one_approval_gives_audit_rows_that_differ_in_status(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 11.8, 13.15."""
    assert AUDIT_COLUMNS == EXPECTED_COLUMNS
    _approve_preserve_evidence_at(10, cascade, storage)

    rows = audit_rows(storage.list_actions(incident_id=INCIDENT_ID))

    assert [tuple(row) for row in rows] == [EXPECTED_COLUMNS, EXPECTED_COLUMNS]
    approved, simulated = rows
    assert (approved["Status"], simulated["Status"]) == ("approved", "simulated")
    assert approved["Action ID"] == simulated["Action ID"]
    assert approved["Action type"] == simulated["Action type"] == "preserve_evidence"
    assert approved["Sequence"] < simulated["Sequence"]
    assert approved["Executed at (UTC)"] == "-"
    assert str(simulated["Outcome"]).startswith("SIMULATION ONLY: ")


def test_export_at_cursor_10_holds_the_high_incident_and_two_recommendations(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 11.9."""
    _approve_preserve_evidence_at(10, cascade, storage)
    frame = cascade.frame(10)
    entries = storage.list_actions(incident_id=INCIDENT_ID)

    payload = json.loads(incident_export(frame, INCIDENT_ID, entries))

    assert payload["incident"]["incident_id"] == INCIDENT_ID
    assert payload["incident"]["severity"] == Severity.HIGH.value
    assert [r["action_type"] for r in payload["recommendations"]] == [
        "preserve_evidence",
        "pause_ingestion",
    ]
    assert len(payload["evidence_events"]) == 10
    assert [e["action"]["status"] for e in payload["audit_history"]] == [
        ActionStatus.APPROVED.value,
        ActionStatus.SIMULATED.value,
    ]
    assert payload["note"] == "correlated, not proven"


def test_panel_constants_contain_no_forbidden_wording_or_overclaim() -> None:
    """Validates: Requirements 5.5, 10.5."""
    constants = {
        name: value
        for name, value in vars(playbook).items()
        if name.isupper() and isinstance(value, str)
    }
    assert {"APPROVE_LABEL", "APPROVE_HELP", "REJECT_HELP", "SIMULATION_ONLY"} <= set(constants)
    for name, text in constants.items():
        assert not contains_forbidden_wording(text), name
        assert not OVERCLAIM.search(text), name
