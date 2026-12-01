"""Cross-source correlation policy interface."""

from collections.abc import Sequence

from core.event_schema import DriftAlert, NormalizedEvent


def correlate_events(
    events: Sequence[NormalizedEvent],
    alerts: Sequence[DriftAlert],
    *,
    window_seconds: int = 60,
) -> list[tuple[str, ...]]:
    """Return deterministic groups of evidence event IDs.

    Implement entity-link, source-combination, idempotency, and window rules under SPEC-04.
    Temporal proximity alone must never establish a relationship.
    """
    raise NotImplementedError("Implement evidence correlation under SPEC-04.")
