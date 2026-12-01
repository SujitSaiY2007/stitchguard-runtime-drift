"""Evidence-linked event timeline presentation interface."""

from collections.abc import Sequence

from core.event_schema import NormalizedEvent


def render_incident_timeline(events: Sequence[NormalizedEvent]) -> None:
    """Render events in deterministic UTC order with source-specific markers."""
    raise NotImplementedError("Implement the incident timeline under SPEC-05.")
