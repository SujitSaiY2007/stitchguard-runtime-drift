"""SQLite persistence interface for domain records."""

from pathlib import Path

from core.event_schema import ContainmentAction, CorrelatedIncident


class SQLiteStorage:
    """Own SQLite schema and persistence lifecycle.

    Storage must persist domain data only; detection and policy stay in core modules.
    """

    def __init__(self, database_path: Path) -> None:
        """Configure a repository-local database path."""
        self.database_path = database_path

    def initialize(self) -> None:
        """Create or migrate the local schema."""
        raise NotImplementedError("Implement SQLite schema initialization under SPEC-05/06.")

    def save_incident(self, incident: CorrelatedIncident) -> None:
        """Persist a validated incident snapshot."""
        raise NotImplementedError("Implement incident persistence under SPEC-05.")

    def list_incidents(self, *, limit: int = 100) -> list[CorrelatedIncident]:
        """Return the most recent validated incident snapshots."""
        raise NotImplementedError("Implement incident queries under SPEC-05.")

    def record_action(self, action: ContainmentAction) -> None:
        """Persist a simulation-only action and its audit metadata."""
        raise NotImplementedError("Implement action audit persistence under SPEC-06.")
