"""Simulation-only response recommendation and audit interface."""

from datetime import datetime

from core.event_schema import ContainmentAction, CorrelatedIncident


def recommend_containment(incident: CorrelatedIncident) -> ContainmentAction:
    """Return an auditable proposed action without executing any host operation.

    Implement recommendation mapping under SPEC-06.
    """
    raise NotImplementedError("Implement safe recommendations under SPEC-06.")


def simulate_containment(
    action: ContainmentAction,
    *,
    actor: str,
    confirmed: bool,
    executed_at: datetime,
) -> ContainmentAction:
    """Record an in-application simulation after explicit confirmation.

    This function must never call operating-system, shell, process, or firewall APIs.
    Implement safe state transitions under SPEC-06.
    """
    raise NotImplementedError("Implement the application-only simulator under SPEC-06.")
