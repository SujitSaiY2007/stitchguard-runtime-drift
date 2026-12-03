"""SQLite audit storage for incidents and simulation-only containment actions.

Storage persists validated domain records and nothing else. Scoring,
correlation, policy and UI logic stay in their own modules, so this module
imports only ``core.event_schema`` from the application.

Schema version 1 (``PRAGMA user_version``):

- ``incidents``: one row per ``incident_id``. Saving an existing ID replaces
  its JSON and moves it to the front of ``list_incidents`` through
  ``saved_seq``, a counter that avoids reading the wall clock.
- ``actions``: append-only. Every recorded status change of an action is a new
  row, so the audit history keeps proposed, approved, rejected and simulated
  snapshots side by side. ``mode`` is constrained to ``simulation``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from core.event_schema import ContainmentAction, CorrelatedIncident

MEMORY_DATABASE = ":memory:"
SCHEMA_VERSION = 1

_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS incidents (
        incident_id   TEXT PRIMARY KEY,
        severity      TEXT NOT NULL,
        start_time    TEXT NOT NULL,
        end_time      TEXT NOT NULL,
        payload_json  TEXT NOT NULL,
        saved_seq     INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS actions (
        seq               INTEGER PRIMARY KEY AUTOINCREMENT,
        action_id         TEXT NOT NULL,
        incident_id       TEXT NOT NULL REFERENCES incidents(incident_id),
        action_type       TEXT NOT NULL,
        status            TEXT NOT NULL,
        mode              TEXT NOT NULL CHECK (mode = 'simulation'),
        created_at        TEXT NOT NULL,
        executed_at       TEXT,
        payload_json      TEXT NOT NULL,
        before_state_json TEXT,
        after_state_json  TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS actions_by_incident ON actions(incident_id, seq)",
)

# PRAGMA statements do not accept bound parameters, so these are fixed literals.
_ENABLE_FOREIGN_KEYS = "PRAGMA foreign_keys = ON"
_READ_SCHEMA_VERSION = "PRAGMA user_version"
_WRITE_SCHEMA_VERSION = "PRAGMA user_version = 1"

_UPSERT_INCIDENT = """
    INSERT INTO incidents (
        incident_id, severity, start_time, end_time, payload_json, saved_seq
    )
    VALUES (?, ?, ?, ?, ?, (SELECT COALESCE(MAX(saved_seq), 0) + 1 FROM incidents))
    ON CONFLICT(incident_id) DO UPDATE SET
        severity = excluded.severity,
        start_time = excluded.start_time,
        end_time = excluded.end_time,
        payload_json = excluded.payload_json,
        saved_seq = excluded.saved_seq
"""
_SELECT_INCIDENT = "SELECT payload_json FROM incidents WHERE incident_id = ?"
_LIST_INCIDENTS = "SELECT payload_json FROM incidents ORDER BY saved_seq DESC LIMIT ?"

_INSERT_ACTION = """
    INSERT INTO actions (
        action_id, incident_id, action_type, status, mode, created_at, executed_at,
        payload_json, before_state_json, after_state_json
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
_LIST_ACTIONS = (
    "SELECT seq, payload_json, before_state_json, after_state_json "
    "FROM actions ORDER BY seq ASC"
)
_LIST_ACTIONS_FOR_INCIDENT = (
    "SELECT seq, payload_json, before_state_json, after_state_json "
    "FROM actions WHERE incident_id = ? ORDER BY seq ASC"
)


class StorageError(RuntimeError):
    """A storage operation failed or was called in the wrong lifecycle state."""


@dataclass(frozen=True)
class AuditEntry:
    """One append-only audit row: an action snapshot and optional environment states.

    ``before_state`` and ``after_state`` are read-only views of the JSON objects
    that were recorded, or ``None`` when no state was recorded.
    """

    sequence: int
    action: ContainmentAction
    before_state: Mapping[str, object] | None
    after_state: Mapping[str, object] | None

    def as_json(self) -> dict[str, object]:
        """Return a JSON-safe dict copy, as consumed by the pipeline incident export."""
        return {
            "sequence": self.sequence,
            "action": self.action.model_dump(mode="json"),
            "before_state": _copy_state(self.before_state),
            "after_state": _copy_state(self.after_state),
        }


class SQLiteStorage:
    """Local SQLite audit store for incidents and simulation-only actions.

    One connection is opened by ``initialize`` with ``check_same_thread=False``
    and every operation holds a ``threading.Lock``, so one instance can be shared
    across Streamlit script threads. With ``":memory:"`` the database lives for
    the lifetime of the instance's connection. All queries use bound parameters.
    """

    def __init__(self, database_path: Path | str) -> None:
        """Configure a file path (``Path``) or the string ``":memory:"``."""
        if isinstance(database_path, str):
            if database_path != MEMORY_DATABASE:
                raise ValueError(
                    f"database path must be a Path or {MEMORY_DATABASE!r}, got {database_path!r}"
                )
        elif not isinstance(database_path, Path):
            raise TypeError(
                f"database path must be a Path or {MEMORY_DATABASE!r}, "
                f"got {type(database_path).__name__}"
            )
        self.database_path: Path | str = database_path
        self._lock = threading.Lock()
        self._connection: sqlite3.Connection | None = None

    # Lifecycle -----------------------------------------------------------------

    def initialize(self) -> None:
        """Open the connection and create the schema-v1 tables if absent.

        Creates the parent directory of a file path, enables foreign keys and
        sets ``PRAGMA user_version`` to 1. Repeated calls keep existing data.
        """
        with self._lock:
            connection = self._connection
            opened = connection is None
            if connection is None:
                connection = self._connect()
            try:
                self._create_schema(connection)
            except StorageError:
                # A connection opened by this call must not stay half-initialized.
                if opened:
                    connection.close()
                raise
            self._connection = connection

    def close(self) -> None:
        """Close the connection. Later operations require ``initialize`` again."""
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def __enter__(self) -> SQLiteStorage:
        """Return this storage. Call ``initialize`` before using it."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the connection."""
        self.close()

    # Incidents -----------------------------------------------------------------

    def save_incident(self, incident: CorrelatedIncident) -> None:
        """Insert the incident, or replace its stored JSON when the ID exists."""
        fields = incident.model_dump(mode="json")
        parameters = (
            incident.incident_id,
            incident.severity.value,
            fields["start_time"],
            fields["end_time"],
            incident.model_dump_json(),
        )
        with self._lock:
            connection = self._require_connection()
            try:
                with connection:
                    connection.execute(_UPSERT_INCIDENT, parameters)
            except sqlite3.Error as exc:
                raise StorageError(
                    f"could not save incident {incident.incident_id}: {exc}"
                ) from exc

    def get_incident(self, incident_id: str) -> CorrelatedIncident | None:
        """Return the stored incident with this ID, or ``None``."""
        with self._lock:
            connection = self._require_connection()
            try:
                row = connection.execute(_SELECT_INCIDENT, (incident_id,)).fetchone()
            except sqlite3.Error as exc:
                raise StorageError(f"could not read incident {incident_id}: {exc}") from exc
        if row is None:
            return None
        return CorrelatedIncident.model_validate_json(row[0])

    def list_incidents(self, *, limit: int = 100) -> list[CorrelatedIncident]:
        """Return up to ``limit`` incidents, most recently saved first."""
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        with self._lock:
            connection = self._require_connection()
            try:
                rows = connection.execute(_LIST_INCIDENTS, (limit,)).fetchall()
            except sqlite3.Error as exc:
                raise StorageError(f"could not list incidents: {exc}") from exc
        return [CorrelatedIncident.model_validate_json(row[0]) for row in rows]

    # Actions -------------------------------------------------------------------

    def record_action(
        self,
        action: ContainmentAction,
        *,
        before_state: Mapping[str, object] | None = None,
        after_state: Mapping[str, object] | None = None,
    ) -> int:
        """Append one audit row for this action snapshot and return its sequence.

        ``before_state`` and ``after_state`` must be JSON-safe mappings (for
        example ``SimulatedEnvironment.model_dump(mode="json")``). The incident
        must already be saved.
        """
        before_json = _encode_state(action.action_id, "before_state", before_state)
        after_json = _encode_state(action.action_id, "after_state", after_state)
        fields = action.model_dump(mode="json")
        parameters = (
            action.action_id,
            action.incident_id,
            action.action_type.value,
            action.status.value,
            action.mode,
            fields["created_at"],
            fields["executed_at"],
            action.model_dump_json(),
            before_json,
            after_json,
        )
        with self._lock:
            connection = self._require_connection()
            try:
                with connection:
                    cursor = connection.execute(_INSERT_ACTION, parameters)
            except sqlite3.IntegrityError as exc:
                if "FOREIGN KEY" in str(exc).upper():
                    raise StorageError(
                        f"incident {action.incident_id} is not stored; "
                        "save it before recording actions"
                    ) from exc
                raise StorageError(
                    f"could not record action {action.action_id}: {exc}"
                ) from exc
            except sqlite3.Error as exc:
                raise StorageError(
                    f"could not record action {action.action_id}: {exc}"
                ) from exc
        sequence = cursor.lastrowid
        if sequence is None:
            raise StorageError(f"no sequence returned for action {action.action_id}")
        return sequence

    def list_actions(self, *, incident_id: str | None = None) -> list[AuditEntry]:
        """Return audit entries in insertion order, optionally for one incident."""
        with self._lock:
            connection = self._require_connection()
            try:
                if incident_id is None:
                    rows = connection.execute(_LIST_ACTIONS).fetchall()
                else:
                    rows = connection.execute(
                        _LIST_ACTIONS_FOR_INCIDENT, (incident_id,)
                    ).fetchall()
            except sqlite3.Error as exc:
                raise StorageError(f"could not list actions: {exc}") from exc
        return [
            AuditEntry(
                sequence=int(sequence),
                action=ContainmentAction.model_validate_json(payload),
                before_state=_decode_state(before_json),
                after_state=_decode_state(after_json),
            )
            for sequence, payload, before_json, after_json in rows
        ]

    # Internals -----------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        """Open the single connection; the caller holds the lock."""
        if isinstance(self.database_path, Path):
            try:
                self.database_path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise StorageError(
                    f"could not create directory for database {self.database_path}: {exc}"
                ) from exc
            target = str(self.database_path)
        else:
            target = MEMORY_DATABASE
        try:
            connection = sqlite3.connect(target, check_same_thread=False)
        except sqlite3.Error as exc:
            raise StorageError(f"could not open database {self.database_path}: {exc}") from exc
        return connection

    def _create_schema(self, connection: sqlite3.Connection) -> None:
        """Enable foreign keys and create the schema-v1 objects if absent."""
        try:
            # Foreign keys are off by default and are a per-connection setting.
            connection.execute(_ENABLE_FOREIGN_KEYS)
            version = connection.execute(_READ_SCHEMA_VERSION).fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise StorageError(
                    f"database {self.database_path} has schema version {version}; "
                    f"expected {SCHEMA_VERSION}"
                )
            for statement in _SCHEMA_STATEMENTS:
                connection.execute(statement)
            if version == 0:
                connection.execute(_WRITE_SCHEMA_VERSION)
            connection.commit()
        except sqlite3.Error as exc:
            raise StorageError(
                f"could not initialize database {self.database_path}: {exc}"
            ) from exc

    def _require_connection(self) -> sqlite3.Connection:
        """Return the open connection; the caller holds the lock."""
        if self._connection is None:
            raise StorageError("storage is not initialized; call initialize() first")
        return self._connection


def _encode_state(
    action_id: str, name: str, state: Mapping[str, object] | None
) -> str | None:
    """Serialize a JSON-safe state mapping, or return ``None`` when absent."""
    if state is None:
        return None
    try:
        return json.dumps(dict(state), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StorageError(f"action {action_id}: {name} is not JSON-safe: {exc}") from exc


def _decode_state(text: str | None) -> Mapping[str, object] | None:
    """Decode a stored state into a read-only mapping, or ``None``."""
    if text is None:
        return None
    decoded = json.loads(text)
    if not isinstance(decoded, dict):
        raise StorageError("stored state is not a JSON object")
    return MappingProxyType(decoded)


def _copy_state(state: Mapping[str, object] | None) -> dict[str, object] | None:
    """Return an independent plain-dict copy of a JSON-safe state."""
    if state is None:
        return None
    return json.loads(json.dumps(dict(state)))
