"""Incident evidence explanation presentation interface."""

from core.event_schema import CorrelatedIncident, NormalizedEvent


def render_evidence_panel(
    incident: CorrelatedIncident,
    events: dict[str, NormalizedEvent],
) -> None:
    """Explain shared entity keys, time deltas, measurements, and triggered rules."""
    raise NotImplementedError("Implement evidence inspection under SPEC-05.")
