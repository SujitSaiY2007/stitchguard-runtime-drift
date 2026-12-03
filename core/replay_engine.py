"""Deterministic JSONL replay orchestration and validation reporting."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from adapters.replay_adapter import ReplaySourceError, iter_jsonl
from core.event_normalizer import normalize_event
from core.event_schema import NormalizedEvent


@dataclass(frozen=True, slots=True)
class ReplayIssue:
    """A file-level or line-level replay problem."""

    line_number: int | None
    message: str

    def display(self) -> str:
        """Return a concise message suitable for the application UI."""
        if self.line_number is None:
            return self.message
        return f"Line {self.line_number}: {self.message}"


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Immutable result of one deterministic scenario replay."""

    source_name: str
    events: tuple[NormalizedEvent, ...]
    issues: tuple[ReplayIssue, ...]
    records_seen: int

    @property
    def is_clean(self) -> bool:
        """Whether every non-empty source line passed parsing and validation."""
        return not self.issues

    @property
    def skipped_records(self) -> int:
        """Number of source rows that were not accepted as normalized events."""
        return len(self.issues)


def _validation_message(error: ValidationError) -> str:
    """Summarize Pydantic errors without echoing the rejected input payload."""
    details: list[str] = []
    for item in error.errors():
        location = ".".join(str(part) for part in item.get("loc", ())) or "<event>"
        details.append(f"{location}: {item.get('msg', 'invalid value')}")
    return "Event contract validation failed: " + "; ".join(details)


def replay_jsonl(path: Path) -> ReplayResult:
    """Read, normalize, and validate a JSONL scenario in deterministic file order.

    Invalid rows are reported with their source line numbers and skipped. A
    missing or unreadable file becomes a file-level issue rather than crashing
    the Streamlit application. The function has no network or host side effects.
    """
    events: list[NormalizedEvent] = []
    issues: list[ReplayIssue] = []
    records_seen = 0

    try:
        for row in iter_jsonl(path):
            records_seen += 1
            if row.error is not None:
                issues.append(ReplayIssue(line_number=row.line_number, message=row.error))
                continue

            if row.payload is None:
                issues.append(
                    ReplayIssue(
                        line_number=row.line_number,
                        message="Replay adapter returned neither a payload nor an error",
                    )
                )
                continue

            try:
                events.append(normalize_event(row.payload))
            except ValidationError as exc:
                issues.append(
                    ReplayIssue(
                        line_number=row.line_number,
                        message=_validation_message(exc),
                    )
                )
    except ReplaySourceError as exc:
        issues.append(ReplayIssue(line_number=None, message=str(exc)))

    return ReplayResult(
        source_name=path.name,
        events=tuple(events),
        issues=tuple(issues),
        records_seen=records_seen,
    )
