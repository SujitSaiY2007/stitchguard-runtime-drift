"""Deterministic JSONL fixture replay interface."""

from collections.abc import Iterator
from pathlib import Path


def iter_jsonl_records(path: Path) -> Iterator[dict[str, object]]:
    """Yield decoded JSON objects in file order with line-aware errors.

    Implement deterministic parsing and diagnostics under SPEC-03.
    """
    raise NotImplementedError("Implement deterministic JSONL replay under SPEC-03.")
