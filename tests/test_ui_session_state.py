"""Playbook session state across Reset, scenario change and live escalation.

The replay and playbook helpers take a plain dict as session state, so no
Streamlit script runs here. Storage is a real in-memory ``SQLiteStorage``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from config import SCENARIO_FILES
from core.event_schema import ActionStatus, ActionType, ContainmentAction, Severity
from core.pipeline import PipelineResult, ReplayFrame, run_scenario
from core.policy_engine import ServiceState
from database.storage import SQLiteStorage
from ui.playbook_panel import (
    PLAYBOOK_ERROR_KEY,
    action_status,
    current_environment,
    handle_approve,
    handle_reject,
)
from ui.replay_controls import (
    ACTION_STATUS_KEY,
    CURSOR_KEY,
    LAST_SIMULATION_KEY,
    SIMULATED_ACTIONS_KEY,
    apply_command,
    ensure_state,
)

CASCADE = "Cascading Failure"
ISOLATED = "Isolated Anomaly"
INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
HOST_ID = "stitchguard-host-01"
SERVICE_ID = "checkout-worker"
PLAYBOOK_KEYS = (SIMULATED_ACTIONS_KEY, ACTION_STATUS_KEY, LAST_SIMULATION_KEY)


def _clock() -> datetime:
    return datetime(2026, 12, 2, 9, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def cascade() -> PipelineResult:
    return run_scenario(SCENARIO_FILES[CASCADE])


@pytest.fixture(scope="module")
def isolated() -> PipelineResult:
    return run_scenario(SCENARIO_FILES[ISOLATED])


@pytest.fixture
def storage() -> Iterator[SQLiteStorage]:
    with SQLiteStorage(":memory:") as store:
        store.initialize()
        yield store


def _state(result: PipelineResult, scenario: str = CASCADE) -> dict[str, Any]:
    state: dict[str, Any] = {}
    ensure_state(scenario, result, state)
    return state


def _action(frame: ReplayFrame, action_type: ActionType) -> ContainmentAction:
    for action in frame.recommendations_for(INCIDENT_ID):
        if action.action_type == action_type:
            return action
    raise AssertionError(f"{action_type.value} is not recommended at cursor {frame.cursor}")


def _approve(
    state: dict[str, Any], frame: ReplayFrame, action_type: ActionType, storage: SQLiteStorage
) -> None:
    record = handle_approve(
        state, frame=frame, action=_action(frame, action_type), storage=storage, clock=_clock
    )
    assert record is not None, state.get(PLAYBOOK_ERROR_KEY)


def _approve_high_actions(
    state: dict[str, Any], cascade: PipelineResult, storage: SQLiteStorage
) -> ReplayFrame:
    high = cascade.frame(10)
    assert high.incident(INCIDENT_ID).incident.severity == Severity.HIGH
    _approve(state, high, ActionType.PRESERVE_EVIDENCE, storage)
    _approve(state, high, ActionType.PAUSE_INGESTION, storage)
    return high


def test_reset_clears_session_simulations_and_keeps_audit_rows(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 14.15, 13.15."""
    state = _state(cascade)
    _approve_high_actions(state, cascade, storage)
    assert len(state[SIMULATED_ACTIONS_KEY]) == 2
    rows_before = storage.list_actions(incident_id=INCIDENT_ID)
    assert len(rows_before) == 4

    for command in ("step", "reveal_all"):
        state[CURSOR_KEY] = 10
        snapshot = {key: state[key] for key in PLAYBOOK_KEYS}
        apply_command(state, command, len(cascade.events))
        assert {key: state[key] for key in PLAYBOOK_KEYS} == snapshot

    assert apply_command(state, "reset", len(cascade.events)) == 0
    assert state[SIMULATED_ACTIONS_KEY] == ()
    assert state[ACTION_STATUS_KEY] == {}
    assert state[LAST_SIMULATION_KEY] is None
    assert storage.list_actions(incident_id=INCIDENT_ID) == rows_before


def test_scenario_change_clears_session_simulations(
    cascade: PipelineResult, isolated: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 8.4."""
    state = _state(cascade)
    _approve_high_actions(state, cascade, storage)

    ensure_state(ISOLATED, isolated, state)

    assert state[SIMULATED_ACTIONS_KEY] == ()
    assert state[ACTION_STATUS_KEY] == {}
    assert state[LAST_SIMULATION_KEY] is None
    assert state[CURSOR_KEY] == len(isolated.events)


def test_high_time_approvals_stay_simulated_after_escalation(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 11.6, 14.14."""
    state = _state(cascade)
    _approve_high_actions(state, cascade, storage)

    critical = cascade.frame(20)
    assert critical.incident(INCIDENT_ID).incident.severity == Severity.CRITICAL
    statuses = {
        action.action_type: action_status(state, action)
        for action in critical.recommendations_for(INCIDENT_ID)
    }
    assert statuses == {
        ActionType.PRESERVE_EVIDENCE: ActionStatus.SIMULATED,
        ActionType.PAUSE_INGESTION: ActionStatus.SIMULATED,
        ActionType.ISOLATE_SERVICE: ActionStatus.PROPOSED,
    }


def test_current_environment_reapplies_high_time_effects_on_the_critical_frame(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 14.11."""
    state = _state(cascade)
    critical = cascade.frame(20)
    assert current_environment(state, critical) == critical.initial_environment

    _approve_high_actions(state, cascade, storage)
    _approve(state, cascade.frame(20), ActionType.ISOLATE_SERVICE, storage)

    initial = critical.initial_environment.get(HOST_ID, SERVICE_ID)
    assert initial is not None and initial.state == ServiceState.DEGRADED
    service = current_environment(state, critical).get(HOST_ID, SERVICE_ID)
    assert service is not None
    assert service.evidence_preserved is True
    assert service.ingestion_paused is True
    assert service.state == ServiceState.ISOLATED

    # The derived environment changes only the target entry.
    others = [s for s in critical.initial_environment.services if s.service_id != SERVICE_ID]
    derived = [
        s for s in current_environment(state, critical).services if s.service_id != SERVICE_ID
    ]
    assert derived == others


def test_stored_incident_follows_the_prefix_result_severity(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 11.3, 14.16."""
    state = _state(cascade)
    high = cascade.frame(10)
    _approve(state, high, ActionType.PRESERVE_EVIDENCE, storage)

    stored = storage.get_incident(INCIDENT_ID)
    assert stored == high.incident(INCIDENT_ID).incident
    assert stored is not None and stored.severity == Severity.HIGH

    critical = cascade.frame(20)
    _approve(state, critical, ActionType.ISOLATE_SERVICE, storage)

    stored = storage.get_incident(INCIDENT_ID)
    assert stored == critical.incident(INCIDENT_ID).incident
    assert stored is not None and stored.severity == Severity.CRITICAL
    simulated = [
        entry.action
        for entry in storage.list_actions(incident_id=INCIDENT_ID)
        if entry.action.status == ActionStatus.SIMULATED
    ]
    assert [action.executed_at for action in simulated] == [high.replay_time, critical.replay_time]


def test_reject_records_the_decision_and_leaves_simulations_unchanged(
    cascade: PipelineResult, storage: SQLiteStorage
) -> None:
    """Validates: Requirements 11.4."""
    state = _state(cascade)
    high = cascade.frame(10)
    rejected = handle_reject(
        state,
        frame=high,
        action=_action(high, ActionType.PAUSE_INGESTION),
        storage=storage,
        clock=_clock,
    )

    assert rejected is not None and rejected.status == ActionStatus.REJECTED
    assert state[SIMULATED_ACTIONS_KEY] == ()
    assert current_environment(state, high) == high.initial_environment
    assert [e.action.status for e in storage.list_actions()] == [ActionStatus.REJECTED]


def test_storage_failure_leaves_session_state_unchanged(cascade: PipelineResult) -> None:
    """Validates: Requirements 11.10."""
    state = _state(cascade)
    high = cascade.frame(10)
    snapshot = dict(state)
    broken = SQLiteStorage(":memory:")  # never initialized, so every call fails

    approved = handle_approve(
        state,
        frame=high,
        action=_action(high, ActionType.PRESERVE_EVIDENCE),
        storage=broken,
        clock=_clock,
    )
    rejected = handle_reject(
        state,
        frame=high,
        action=_action(high, ActionType.PAUSE_INGESTION),
        storage=broken,
        clock=_clock,
    )

    assert approved is None and rejected is None
    assert "initialize" in state.pop(PLAYBOOK_ERROR_KEY)
    assert state == snapshot
