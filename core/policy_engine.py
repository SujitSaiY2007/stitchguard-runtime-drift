"""Simulation-only containment recommendations, approval decisions and rehearsals.

Nothing in this module reaches the host. Imports are limited to ``__future__``,
``collections.abc``, ``dataclasses``, ``datetime``, ``enum``, ``typing``, ``pydantic``
and ``core.event_schema``. State changes are new immutable values; the module holds
no mutable module-level state and reads no wall clock. Decision time arrives inside
``ApprovalDecision``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from pydantic import StrictBool, field_validator, model_validator

from core.event_schema import (
    ActionStatus,
    ActionType,
    ContainmentAction,
    CorrelatedIncident,
    DomainModel,
    EventType,
    Identifier,
    NormalizedEvent,
    Severity,
)

POLICY_ACTOR = "stitchguard-policy"
SIMULATION_PREFIX = "SIMULATION ONLY: "


def _require_utc(value: datetime) -> datetime:
    """Reject naive or non-UTC datetimes and return an explicit UTC value."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be timezone-aware and use a zero UTC offset")
    return value.astimezone(timezone.utc)


# --------------------------------------------------------------------------- rules


@dataclass(frozen=True)
class PolicyRule:
    """One row of the policy rule table.

    A rule matches an incident when the incident severity is in ``severities`` and
    every type in ``required_event_types`` is present in the incident evidence.
    Collections are stored as frozensets so a rule cannot change after creation.
    """

    rule_id: str
    severities: frozenset[Severity]
    required_event_types: frozenset[EventType]
    action_type: ActionType
    rationale: str

    def __post_init__(self) -> None:
        action_type = ActionType(self.action_type)
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise ValueError(f"Policy rule for {action_type.value} has an empty rule_id")
        severities = frozenset(Severity(item) for item in self.severities)
        if not severities:
            raise ValueError(f"Policy rule {self.rule_id}: severities must not be empty")
        if not isinstance(self.rationale, str) or not self.rationale.strip():
            raise ValueError(f"Policy rule {self.rule_id}: rationale must not be empty")
        required = frozenset(EventType(item) for item in self.required_event_types)
        object.__setattr__(self, "severities", severities)
        object.__setattr__(self, "required_event_types", required)
        object.__setattr__(self, "action_type", action_type)

    def matches(self, severity: Severity, evidence_types: frozenset[EventType]) -> bool:
        """Return whether this rule applies to the severity and evidence types."""
        return severity in self.severities and self.required_event_types <= evidence_types


DEFAULT_POLICY_RULES: tuple[PolicyRule, ...] = (
    PolicyRule(
        rule_id="PR-PRESERVE-EVIDENCE",
        severities=frozenset({Severity.HIGH, Severity.CRITICAL}),
        required_event_types=frozenset(),
        action_type=ActionType.PRESERVE_EVIDENCE,
        rationale=(
            "Linked evidence should be kept intact before any containment step is rehearsed."
        ),
    ),
    PolicyRule(
        rule_id="PR-PAUSE-INGESTION",
        severities=frozenset({Severity.HIGH, Severity.CRITICAL}),
        required_event_types=frozenset({EventType.NETWORK}),
        action_type=ActionType.PAUSE_INGESTION,
        rationale=(
            "Outbound network drift is part of the correlated evidence, so pausing the "
            "service's work intake in the rehearsal limits further transfer while the "
            "evidence is reviewed."
        ),
    ),
    PolicyRule(
        rule_id="PR-ISOLATE-SERVICE",
        severities=frozenset({Severity.CRITICAL}),
        required_event_types=frozenset(),
        action_type=ActionType.ISOLATE_SERVICE,
        rationale=(
            "Critical drift across several sources on one service, so rehearsing isolation "
            "shows the containment scope without touching the host."
        ),
    ),
)


# ------------------------------------------------------------- environment models


class ServiceState(StrEnum):
    """State of one service in the in-memory rehearsal model."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    ISOLATED = "isolated"


class SimulatedService(DomainModel):
    """One ``(host_id, service_id)`` entry of the Simulated_Environment."""

    host_id: Identifier
    service_id: Identifier
    state: ServiceState
    ingestion_paused: StrictBool = False
    evidence_preserved: StrictBool = False

    @property
    def key(self) -> tuple[str, str]:
        """Return the ``(host_id, service_id)`` identity of this entry."""
        return (self.host_id, self.service_id)


class SimulatedEnvironment(DomainModel):
    """Immutable in-memory model of services; it has no link to any real host.

    Entries are stored sorted by ``(host_id, service_id)`` and each pair appears once.
    """

    services: tuple[SimulatedService, ...] = ()

    @field_validator("services")
    @classmethod
    def services_are_sorted_and_unique(
        cls, value: tuple[SimulatedService, ...]
    ) -> tuple[SimulatedService, ...]:
        """Sort entries by ``(host_id, service_id)`` and reject duplicate pairs."""
        ordered = tuple(sorted(value, key=lambda service: service.key))
        for previous, current in zip(ordered, ordered[1:]):
            if previous.key == current.key:
                raise ValueError(
                    f"duplicate service entry host_id={current.host_id} "
                    f"service_id={current.service_id}"
                )
        return ordered

    def get(self, host_id: str, service_id: str) -> SimulatedService | None:
        """Return the entry for ``(host_id, service_id)``, or ``None`` when absent."""
        for service in self.services:
            if service.host_id == host_id and service.service_id == service_id:
                return service
        return None

    def with_service(self, service: SimulatedService) -> SimulatedEnvironment:
        """Return a new environment with the matching entry replaced by ``service``.

        Only an existing entry can be replaced, so the set of entries never grows.

        Raises:
            LookupError: No entry has the same ``(host_id, service_id)``.
        """
        if self.get(service.host_id, service.service_id) is None:
            raise LookupError(
                f"no service entry host_id={service.host_id} service_id={service.service_id}"
            )
        return SimulatedEnvironment(
            services=tuple(
                service if existing.key == service.key else existing
                for existing in self.services
            )
        )


class ApprovalDecision(DomainModel):
    """An explicit human decision on one proposed action.

    ``decided_at`` is Processing_Time supplied by the caller's injected clock.
    """

    actor: Identifier
    approved: StrictBool
    decided_at: datetime

    @field_validator("decided_at")
    @classmethod
    def decided_at_is_utc(cls, value: datetime) -> datetime:
        """Require a UTC decision time."""
        return _require_utc(value)


class SimulationRecord(DomainModel):
    """Result of one rehearsal: the simulated action and the model before and after."""

    action: ContainmentAction
    before: SimulatedEnvironment
    after: SimulatedEnvironment

    @model_validator(mode="after")
    def action_is_simulated(self) -> SimulationRecord:
        """Require the recorded action to be in the ``simulated`` status."""
        if self.action.status != ActionStatus.SIMULATED:
            raise ValueError(
                f"action {self.action.action_id} is {self.action.status.value}, "
                "expected simulated"
            )
        return self


# ---------------------------------------------------------------- recommendations


def _proposed_action(incident: CorrelatedIncident, rule: PolicyRule) -> ContainmentAction:
    """Build the proposed simulation-only action that ``rule`` recommends."""
    return ContainmentAction(
        action_id=f"ACT-{incident.incident_id}-{rule.action_type.value}",
        incident_id=incident.incident_id,
        action_type=rule.action_type,
        status=ActionStatus.PROPOSED,
        created_at=incident.end_time,
        requested_by=POLICY_ACTOR,
        rationale=rule.rationale,
        audit_details={
            "policy_rule_id": rule.rule_id,
            "target_host_id": incident.host_id,
            "target_service_id": incident.service_id,
            "evidence_count": len(incident.evidence_event_ids),
            "simulation_only": True,
        },
    )


def recommend_actions(
    incident: CorrelatedIncident,
    evidence_types: Iterable[EventType],
    *,
    rules: tuple[PolicyRule, ...] = DEFAULT_POLICY_RULES,
) -> tuple[ContainmentAction, ...]:
    """Return proposed simulation-only actions for one incident.

    Rules are evaluated in table order. A rule matches when the incident severity is
    in its severities and all its required event types are in ``evidence_types``.
    Only the first matching rule of each ``ActionType`` produces an action.
    ``created_at`` is the incident ``end_time`` (event time), so output is
    deterministic and has no side effects.

    Args:
        incident: The incident to recommend actions for.
        evidence_types: Event types present in the incident evidence.
        rules: Policy rule table; defaults to ``DEFAULT_POLICY_RULES``.

    Returns:
        Proposed actions in table order, one per ``ActionType`` at most.
    """
    present = frozenset(EventType(item) for item in evidence_types)
    actions: list[ContainmentAction] = []
    used_types: set[ActionType] = set()
    for rule in rules:
        if rule.action_type in used_types or not rule.matches(incident.severity, present):
            continue
        used_types.add(rule.action_type)
        actions.append(_proposed_action(incident, rule))
    return tuple(actions)


def initial_environment(
    events: Sequence[NormalizedEvent], incidents: Sequence[CorrelatedIncident]
) -> SimulatedEnvironment:
    """Build the starting rehearsal model from replayed events and incidents.

    One entry is added per distinct ``(host_id, service_id)`` in ``events``. An entry
    is ``degraded`` when an incident targets that pair and ``healthy`` otherwise.
    Both flags start false.
    """
    targeted = {(incident.host_id, incident.service_id) for incident in incidents}
    pairs = sorted({(event.host_id, event.service_id) for event in events})
    return SimulatedEnvironment(
        services=tuple(
            SimulatedService(
                host_id=host_id,
                service_id=service_id,
                state=(
                    ServiceState.DEGRADED
                    if (host_id, service_id) in targeted
                    else ServiceState.HEALTHY
                ),
            )
            for host_id, service_id in pairs
        )
    )


# ------------------------------------------------------- approval and simulation
#
# State machine: proposed --decide(approved)--> approved --simulate--> simulated
#                proposed --decide(rejected)--> rejected
# Every transition returns a new, fully re-validated ContainmentAction.

_NO_HOST_CHANGE = "No host, process, network or service was changed."


class ApprovalRequiredError(Exception):
    """A simulation was requested for an action that has no approving decision."""


class InvalidTransitionError(ValueError):
    """An approval decision was applied to an action that is not ``proposed``."""


def _revalidated(action: ContainmentAction, **updates: object) -> ContainmentAction:
    """Return ``action`` with ``updates`` applied and every contract check re-run.

    ``model_validate`` returns a model instance unchecked, so the action is dumped
    to a plain mapping first. This keeps the ``ContainmentAction`` validators (UTC
    times, ``executed_at >= created_at``, simulated requires ``executed_at``) in force.
    """
    return ContainmentAction.model_validate({**action.model_dump(), **updates})


def decide(action: ContainmentAction, decision: ApprovalDecision) -> ContainmentAction:
    """Apply an explicit human decision to a ``proposed`` action.

    An approving decision returns the action as ``approved`` with ``approved_by``; a
    rejecting decision returns it as ``rejected`` with ``rejected_by``. Both add
    ``approval_decided_at``, the ISO 8601 text of ``decision.decided_at``.

    Raises:
        InvalidTransitionError: The action status is not ``proposed``.
    """
    if action.status != ActionStatus.PROPOSED:
        raise InvalidTransitionError(
            f"action {action.action_id} is {action.status.value}, expected proposed"
        )
    if decision.approved:
        status, actor_key = ActionStatus.APPROVED, "approved_by"
    else:
        status, actor_key = ActionStatus.REJECTED, "rejected_by"
    audit_details = {
        **action.audit_details,
        actor_key: decision.actor,
        "approval_decided_at": decision.decided_at.isoformat(),
    }
    return _revalidated(action, status=status, audit_details=audit_details)


def _effect(action: ContainmentAction) -> tuple[str, object, str]:
    """Return ``(SimulatedService field, new value, outcome label)`` for the action."""
    if action.action_type == ActionType.ISOLATE_SERVICE:
        return "state", ServiceState.ISOLATED, "isolated"
    if action.action_type == ActionType.PAUSE_INGESTION:
        return "ingestion_paused", True, "ingestion paused"
    if action.action_type == ActionType.PRESERVE_EVIDENCE:
        return "evidence_preserved", True, "evidence preserved"
    raise ValueError(
        f"action {action.action_id}: unsupported action type {action.action_type}"
    )


def _target_key(action: ContainmentAction) -> tuple[str, str]:
    """Return the ``(target_host_id, target_service_id)`` named in ``audit_details``."""
    host_id = action.audit_details.get("target_host_id")
    service_id = action.audit_details.get("target_service_id")
    if not isinstance(host_id, str) or not isinstance(service_id, str):
        raise ValueError(
            f"action {action.action_id}: audit_details must name target_host_id "
            "and target_service_id"
        )
    return host_id, service_id


def _with_effect(target: SimulatedService, action: ContainmentAction) -> SimulatedService | None:
    """Return ``target`` with the action's effect applied, or ``None`` if already present."""
    field_name, value, _label = _effect(action)
    if getattr(target, field_name) == value:
        return None
    return SimulatedService.model_validate({**target.model_dump(), field_name: value})


def simulate(
    action: ContainmentAction, environment: SimulatedEnvironment, *, executed_at: datetime
) -> SimulationRecord:
    """Rehearse an ``approved`` action against the in-memory environment only.

    Checks run in this order: the action is ``approved``; ``executed_at`` is UTC and
    not earlier than ``created_at``; the target entry exists. Only the target entry
    changes. When it already has the effect, ``after`` equals ``before`` and the
    outcome says so. ``environment`` is immutable, so a refused call changes nothing.

    Args:
        action: An ``approved`` action whose ``audit_details`` name the target.
        environment: The Simulated_Environment before the rehearsal.
        executed_at: Event time of the rehearsal (the Replay_Time), UTC.

    Returns:
        The ``simulated`` action with ``executed_at`` and outcome, and the
        environment before and after.

    Raises:
        ApprovalRequiredError: The action status is not ``approved``.
        ValueError: ``executed_at`` is not UTC or precedes ``created_at``, or the
            target entry is not in ``environment``.
    """
    if action.status != ActionStatus.APPROVED:
        raise ApprovalRequiredError(
            f"action {action.action_id} requires approval (status {action.status.value})"
        )
    if (
        not isinstance(executed_at, datetime)
        or executed_at.tzinfo is None
        or executed_at.utcoffset() != timedelta(0)
    ):
        raise ValueError(
            f"action {action.action_id}: executed_at must be a timezone-aware UTC datetime"
        )
    executed_at = executed_at.astimezone(timezone.utc)
    if executed_at < action.created_at:
        raise ValueError(
            f"action {action.action_id}: executed_at {executed_at.isoformat()} "
            f"precedes created_at {action.created_at.isoformat()}"
        )
    host_id, service_id = _target_key(action)
    target = environment.get(host_id, service_id)
    if target is None:
        raise ValueError(
            f"action {action.action_id}: target host_id={host_id} "
            f"service_id={service_id} is not in the simulated environment"
        )

    label = _effect(action)[2]
    updated = _with_effect(target, action)
    if updated is None:
        after = environment
        outcome = (
            f"{SIMULATION_PREFIX}{service_id} already marked {label} in the in-app model; "
            f"no change recorded. {_NO_HOST_CHANGE}"
        )
    else:
        after = environment.with_service(updated)
        outcome = (
            f"{SIMULATION_PREFIX}{service_id} marked {label} in the in-app model. "
            f"{_NO_HOST_CHANGE}"
        )

    simulated = _revalidated(
        action, status=ActionStatus.SIMULATED, executed_at=executed_at, outcome=outcome
    )
    return SimulationRecord(action=simulated, before=environment, after=after)


def approve_and_simulate(
    action: ContainmentAction,
    environment: SimulatedEnvironment,
    decision: ApprovalDecision,
    *,
    executed_at: datetime,
) -> tuple[ContainmentAction, SimulationRecord]:
    """Approve a ``proposed`` action and rehearse it in one call.

    A non-approving decision is refused before anything else happens, so it can
    never produce a simulation.

    Returns:
        ``(approved action, Simulation_Record)``. Both are new values; the caller
        decides whether to persist them and adopt ``record.after``.

    Raises:
        ApprovalRequiredError: ``decision.approved`` is false.
        InvalidTransitionError: The action status is not ``proposed``.
        ValueError: A ``simulate`` check fails.
    """
    if not decision.approved:
        raise ApprovalRequiredError(
            f"action {action.action_id} requires an approving decision "
            f"(decision by {decision.actor} did not approve)"
        )
    approved = decide(action, decision)
    return approved, simulate(approved, environment, executed_at=executed_at)


def reapply_simulations(
    environment: SimulatedEnvironment, actions: Sequence[ContainmentAction]
) -> SimulatedEnvironment:
    """Re-apply the effects of already simulated actions to an environment.

    Used to carry the Session_Simulations onto the initial environment of a new
    Replay_Frame. Every action must be ``simulated`` (output of ``simulate``); this
    is checked for all actions before any effect is applied. Effects are applied in
    sequence order with the same effect table as ``simulate``. An effect that is
    already present is a no-op, and an action whose target entry is absent from
    ``environment`` is skipped. The function is pure and reads no clock.

    Args:
        environment: The environment to start from, usually a frame's initial one.
        actions: ``simulated`` actions in simulation order.

    Returns:
        A new environment with every applicable effect applied.

    Raises:
        ApprovalRequiredError: An action status is not ``simulated``.
    """
    for action in actions:
        if action.status != ActionStatus.SIMULATED:
            raise ApprovalRequiredError(
                f"action {action.action_id} requires approval (status {action.status.value})"
            )
    current = environment
    for action in actions:
        target = current.get(*_target_key(action))
        if target is None:
            continue
        updated = _with_effect(target, action)
        if updated is not None:
            current = current.with_service(updated)
    return current
