"""Simulation-only containment playbook presentation interface."""

from core.event_schema import ContainmentAction, CorrelatedIncident


def render_playbook_panel(incident: CorrelatedIncident) -> ContainmentAction | None:
    """Collect explicit user confirmation and display an audited simulation result."""
    raise NotImplementedError("Implement the safe playbook panel under SPEC-06.")
