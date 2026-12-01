"""Evidence group to incident construction interface."""

from collections.abc import Sequence

from core.event_schema import CorrelatedIncident, DriftAlert, NormalizedEvent


def build_incidents(
    groups: Sequence[Sequence[NormalizedEvent]],
    alerts: Sequence[DriftAlert],
    *,
    window_seconds: int = 60,
) -> list[CorrelatedIncident]:
    """Build typed incidents with ordered evidence and explicit explanations.

    The output records a correlation hypothesis, not confirmed root cause.
    Implement deterministic incident construction under SPEC-05.
    """
    raise NotImplementedError("Implement incident construction under SPEC-05.")
