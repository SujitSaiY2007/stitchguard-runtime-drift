"""Deterministic JSONL replay input boundary."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast


@dataclass(frozen=True, slots=True)
class ReplayLine:
    """One non-empty JSONL line, retaining its source line number."""

    line_number: int
    payload: dict[str, object] | None
    error: str | None = None


class ReplaySourceError(Exception):
    """Raised when a replay file cannot be opened or read."""


def iter_jsonl(path: Path) -> Iterator[ReplayLine]:
    """Yield records in file order, reporting malformed rows without hiding them.

    Blank lines are ignored. Invalid JSON and non-object JSON values become
    line-level errors so the caller can continue with later records.
    """
    try:
        with path.open("r", encoding="utf-8") as stream:
            for line_number, raw_line in enumerate(stream, start=1):
                if not raw_line.strip():
                    continue

                try:
                    decoded = json.loads(raw_line)
                except json.JSONDecodeError as exc:
                    yield ReplayLine(
                        line_number=line_number,
                        payload=None,
                        error=f"Invalid JSON: {exc.msg} (column {exc.colno})",
                    )
                    continue

                if not isinstance(decoded, dict):
                    yield ReplayLine(
                        line_number=line_number,
                        payload=None,
                        error="JSONL record must be an object",
                    )
                    continue

                yield ReplayLine(
                    line_number=line_number,
                    payload=cast(dict[str, object], decoded),
                )
    except OSError as exc:
        raise ReplaySourceError(
            f"Unable to read scenario '{path.name}': {exc.strerror or str(exc)}"
        ) from exc
