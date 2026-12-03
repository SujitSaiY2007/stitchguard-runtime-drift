"""Unit tests for the SQLite audit storage and its configurable path.

Covers requirement 6 (6.1, 6.2, 6.3, 6.6, 6.7, 6.9, 6.10, 6.11) and 13.1. The
round-trip property for arbitrary incidents and actions lives in
``tests/test_storage_properties.py``.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType

import pytest

import config
from config import DB_PATH_ENV_VAR, DEFAULT_DB_PATH, resolve_db_path
from core.event_schema import (
    ActionStatus,
    ActionType,
    ContainmentAction,
    CorrelatedIncident,
    IncidentStatus,
    Severity,
)
from database.storage import AuditEntry, SQLiteStorage, StorageError

START = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
INITIALIZE_FIRST = re.escape("call initialize() first")


def _incident(first_event_id: str = "cascade-proc-01", **changes: object) -> CorrelatedIncident:
    fields: dict[str, object] = {
        "incident_id": f"INC-{first_event_id}-20261201T100000Z",
        "title": "Correlated critical drift on checkout-worker across 3 sources",
        "severity": Severity.CRITICAL,
        "start_time": START,
        "end_time": START + timedelta(seconds=49),
        "host_id": "stitchguard-host-01",
        "service_id": "checkout-worker",
        "process_id": "pid-2048",
        "evidence_event_ids": [first_event_id, "cascade-net-01", "cascade-hb-01"],
        "alert_ids": ["BL-PROC-CPU:cascade-proc-01"],
        "correlation_window_seconds": 60,
        "explanation": "Probable sequence (correlated, not proven): process drift first.",
    }
    fields.update(changes)
    return CorrelatedIncident.model_validate(fields)


def _action(
    incident: CorrelatedIncident,
    status: ActionStatus = ActionStatus.PROPOSED,
    action_type: ActionType = ActionType.PRESERVE_EVIDENCE,
) -> ContainmentAction:
    details: dict[str, object] = {
        "policy_rule_id": "PR-PRESERVE-EVIDENCE",
        "target_host_id": incident.host_id,
        "target_service_id": incident.service_id,
        "evidence_count": len(incident.evidence_event_ids),
        "simulation_only": True,
    }
    if status in (ActionStatus.APPROVED, ActionStatus.SIMULATED):
        details["approved_by"] = "local-operator"
        details["approval_decided_at"] = "2026-12-02T08:00:00+00:00"
    elif status == ActionStatus.REJECTED:
        details["rejected_by"] = "local-operator"
        details["approval_decided_at"] = "2026-12-02T08:00:00+00:00"
    simulated = status == ActionStatus.SIMULATED
    return ContainmentAction(
        action_id=f"ACT-{incident.incident_id}-{action_type.value}",
        incident_id=incident.incident_id,
        action_type=action_type,
        status=status,
        created_at=incident.end_time,
        executed_at=incident.end_time if simulated else None,
        requested_by="stitchguard-policy",
        rationale="Linked evidence should be kept intact before any containment step is rehearsed.",
        outcome="SIMULATION ONLY: checkout-worker marked evidence preserved." if simulated else None,
        audit_details=details,
    )


def _state(preserved: bool) -> dict[str, object]:
    return {
        "services": [
            {
                "host_id": "stitchguard-host-01",
                "service_id": "checkout-worker",
                "state": "degraded",
                "ingestion_paused": False,
                "evidence_preserved": preserved,
            }
        ]
    }


@pytest.fixture
def storage() -> Iterator[SQLiteStorage]:
    store = SQLiteStorage(":memory:")
    store.initialize()
    try:
        yield store
    finally:
        store.close()


def _user_version(path: Path) -> int:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


def _schema_objects(path: Path) -> set[tuple[str, str]]:
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
    return {(kind, name) for kind, name in rows}


# ------------------------------------------------------------------ paths and lifecycle


def test_memory_storage_round_trips_and_instances_are_independent() -> None:
    incident = _incident()
    with SQLiteStorage(":memory:") as first, SQLiteStorage(":memory:") as second:
        first.initialize()
        second.initialize()
        first.save_incident(incident)
        assert first.get_incident(incident.incident_id) == incident
        assert second.get_incident(incident.incident_id) is None


def test_file_path_creates_missing_parent_dirs_and_schema_v1(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "deeper" / "audit.sqlite3"
    assert not path.parent.exists()
    with SQLiteStorage(path) as store:
        store.initialize()
        assert path.is_file()
        assert _user_version(path) == 1
        assert {
            ("table", "incidents"),
            ("table", "actions"),
            ("index", "actions_by_incident"),
        } <= _schema_objects(path)


def test_initialize_is_idempotent_and_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "audit.sqlite3"
    incident = _incident()
    action = _action(incident)
    with SQLiteStorage(path) as store:
        store.initialize()
        store.save_incident(incident)
        sequence = store.record_action(action, before_state=_state(False))
        store.initialize()
        assert store.get_incident(incident.incident_id) == incident
        assert [entry.sequence for entry in store.list_actions()] == [sequence]

    # A new instance on the same file sees the stored audit history (page reload).
    with SQLiteStorage(path) as reopened:
        reopened.initialize()
        reopened.initialize()
        assert reopened.list_incidents() == [incident]
        entries = reopened.list_actions()
        assert [entry.action for entry in entries] == [action]
        assert entries[0].before_state == _state(False)
    assert _user_version(path) == 1


def test_path_must_be_a_path_or_memory() -> None:
    with pytest.raises(ValueError, match="relative/audit.sqlite3"):
        SQLiteStorage("relative/audit.sqlite3")


# ------------------------------------------------------------------ incidents


def test_save_incident_upserts_the_stored_json(storage: SQLiteStorage) -> None:
    original = _incident()
    replacement = _incident(status=IncidentStatus.ACKNOWLEDGED, severity=Severity.HIGH)
    storage.save_incident(original)
    storage.save_incident(replacement)
    assert storage.get_incident(original.incident_id) == replacement
    assert storage.list_incidents() == [replacement]


def test_get_incident_returns_none_for_unknown_id(storage: SQLiteStorage) -> None:
    assert storage.get_incident("INC-missing-20261201T100000Z") is None


def test_list_incidents_is_most_recently_saved_first_with_limit(
    storage: SQLiteStorage,
) -> None:
    first, second, third = (_incident(f"evt-{n}") for n in (1, 2, 3))
    for incident in (first, second, third):
        storage.save_incident(incident)
    assert storage.list_incidents() == [third, second, first]

    storage.save_incident(first)  # re-saving moves the incident to the front
    assert storage.list_incidents() == [first, third, second]
    assert storage.list_incidents(limit=2) == [first, third]
    assert storage.list_incidents(limit=1) == [first]
    with pytest.raises(ValueError, match="limit"):
        storage.list_incidents(limit=0)


# ------------------------------------------------------------------ actions


def test_record_action_appends_every_status_change(storage: SQLiteStorage) -> None:
    incident = _incident()
    storage.save_incident(incident)
    snapshots = [
        _action(incident, ActionStatus.PROPOSED),
        _action(incident, ActionStatus.APPROVED),
        _action(incident, ActionStatus.SIMULATED),
    ]
    sequences = [storage.record_action(action) for action in snapshots]
    assert sequences == sorted(sequences)
    assert len(set(sequences)) == 3

    entries = storage.list_actions()
    assert [entry.sequence for entry in entries] == sequences
    assert [entry.action for entry in entries] == snapshots
    assert {entry.action.action_id for entry in entries} == {snapshots[0].action_id}
    assert all(entry.before_state is None and entry.after_state is None for entry in entries)


def test_list_actions_filters_by_incident_in_insertion_order(storage: SQLiteStorage) -> None:
    alpha, beta = _incident("evt-alpha"), _incident("evt-beta")
    storage.save_incident(alpha)
    storage.save_incident(beta)
    recorded = [
        _action(alpha, ActionStatus.PROPOSED),
        _action(beta, ActionStatus.PROPOSED, ActionType.ISOLATE_SERVICE),
        _action(alpha, ActionStatus.REJECTED),
        _action(beta, ActionStatus.APPROVED, ActionType.ISOLATE_SERVICE),
    ]
    for action in recorded:
        storage.record_action(action)

    assert [entry.action for entry in storage.list_actions()] == recorded
    assert [entry.action for entry in storage.list_actions(incident_id=alpha.incident_id)] == [
        recorded[0],
        recorded[2],
    ]
    assert [entry.action for entry in storage.list_actions(incident_id=beta.incident_id)] == [
        recorded[1],
        recorded[3],
    ]
    assert storage.list_actions(incident_id="INC-unknown-20261201T100000Z") == []


def test_before_and_after_state_come_back_read_only(storage: SQLiteStorage) -> None:
    incident = _incident()
    storage.save_incident(incident)
    action = _action(incident, ActionStatus.SIMULATED)
    sequence = storage.record_action(
        action, before_state=_state(False), after_state=_state(True)
    )

    (entry,) = storage.list_actions(incident_id=incident.incident_id)
    assert isinstance(entry, AuditEntry)
    assert entry.sequence == sequence
    assert entry.action == action
    assert isinstance(entry.before_state, MappingProxyType)
    assert entry.before_state == _state(False)
    assert entry.after_state == _state(True)
    with pytest.raises(TypeError):
        entry.before_state["services"] = []  # type: ignore[index]

    exported = entry.as_json()
    assert exported == {
        "sequence": sequence,
        "action": action.model_dump(mode="json"),
        "before_state": _state(False),
        "after_state": _state(True),
    }
    assert type(exported["before_state"]) is dict


# ------------------------------------------------------------------ errors


def test_action_for_unsaved_incident_raises_storage_error(storage: SQLiteStorage) -> None:
    incident = _incident("evt-unsaved")
    with pytest.raises(StorageError, match=re.escape(incident.incident_id)):
        storage.record_action(_action(incident))
    assert storage.list_actions() == []


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(lambda store: store.save_incident(_incident()), id="save_incident"),
        pytest.param(lambda store: store.get_incident("INC-x"), id="get_incident"),
        pytest.param(lambda store: store.list_incidents(), id="list_incidents"),
        pytest.param(lambda store: store.record_action(_action(_incident())), id="record_action"),
        pytest.param(lambda store: store.list_actions(), id="list_actions"),
    ],
)
def test_operations_before_initialize_raise_storage_error(operation) -> None:
    store = SQLiteStorage(":memory:")
    with pytest.raises(StorageError, match=INITIALIZE_FIRST):
        operation(store)

    # After close, the storage again requires initialize().
    store.initialize()
    store.close()
    with pytest.raises(StorageError, match=INITIALIZE_FIRST):
        operation(store)


def test_context_manager_closes_the_connection() -> None:
    with SQLiteStorage(":memory:") as store:
        store.initialize()
        store.save_incident(_incident())
    with pytest.raises(StorageError, match=INITIALIZE_FIRST):
        store.list_incidents()


def test_mode_check_rejects_a_hand_written_non_simulation_row(tmp_path: Path) -> None:
    path = tmp_path / "audit.sqlite3"
    incident = _incident()
    with SQLiteStorage(path) as store:
        store.initialize()
        store.save_incident(incident)
        with closing(sqlite3.connect(path)) as raw:
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                raw.execute(
                    "INSERT INTO actions (action_id, incident_id, action_type, status, mode, "
                    "created_at, executed_at, payload_json, before_state_json, after_state_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "ACT-hand-written",
                        incident.incident_id,
                        "isolate_service",
                        "simulated",
                        "host",
                        START.isoformat(),
                        START.isoformat(),
                        "{}",
                        None,
                        None,
                    ),
                )
        assert store.list_actions() == []


# ------------------------------------------------------------------ resolve_db_path


def test_default_db_path_is_under_project_data_dir() -> None:
    assert DEFAULT_DB_PATH.parent == config.PROJECT_ROOT / "data"
    assert DEFAULT_DB_PATH.suffix == ".sqlite3"


def test_resolve_db_path_with_explicit_environ(tmp_path: Path) -> None:
    target = tmp_path / "custom.sqlite3"
    assert resolve_db_path({}) == DEFAULT_DB_PATH
    assert resolve_db_path({"OTHER_DB_PATH": str(target)}) == DEFAULT_DB_PATH
    assert resolve_db_path({DB_PATH_ENV_VAR: "   "}) == DEFAULT_DB_PATH
    assert resolve_db_path({DB_PATH_ENV_VAR: ":memory:"}) == ":memory:"
    resolved = resolve_db_path({DB_PATH_ENV_VAR: str(target)})
    assert isinstance(resolved, Path)
    assert resolved == target


def test_resolve_db_path_reads_os_environ_at_call_time(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(DB_PATH_ENV_VAR, raising=False)
    assert resolve_db_path() == DEFAULT_DB_PATH

    monkeypatch.setenv(DB_PATH_ENV_VAR, ":memory:")
    assert resolve_db_path() == ":memory:"

    target = tmp_path / "env.sqlite3"
    monkeypatch.setenv(DB_PATH_ENV_VAR, str(target))
    assert resolve_db_path() == target

    # The resolved value is directly usable by the storage.
    with SQLiteStorage(resolve_db_path()) as store:
        store.initialize()
        assert store.list_incidents() == []
    assert target.is_file()
