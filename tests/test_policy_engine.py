"""Unit tests for ``core.policy_engine``: rules, recommendations and simulation."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.event_schema import (
    ActionStatus,
    ActionType,
    ContainmentAction,
    CorrelatedIncident,
    EventType,
    NormalizedEvent,
    Severity,
)
from core.policy_engine import (
    DEFAULT_POLICY_RULES,
    POLICY_ACTOR,
    SIMULATION_PREFIX,
    ApprovalDecision,
    ApprovalRequiredError,
    InvalidTransitionError,
    PolicyRule,
    ServiceState,
    SimulatedEnvironment,
    SimulatedService,
    approve_and_simulate,
    decide,
    initial_environment,
    reapply_simulations,
    recommend_actions,
    simulate,
)

POLICY_SOURCE = Path(__file__).resolve().parents[1] / "core" / "policy_engine.py"

T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
END = T0 + timedelta(seconds=49)
REPLAY_TIME = END + timedelta(seconds=1)
DECIDED_AT = datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
INCIDENT_ID = "INC-proc-01-20261201T100000Z"
ALL_TYPES = (EventType.PROCESS, EventType.NETWORK, EventType.HEARTBEAT)
NO_HOST_CHANGE = "No host, process, network or service was changed."

PRESERVE_RATIONALE = (
    "Linked evidence should be kept intact before any containment step is rehearsed."
)
PAUSE_RATIONALE = (
    "Outbound network drift is part of the correlated evidence, so pausing the service's "
    "work intake in the rehearsal limits further transfer while the evidence is reviewed."
)
ISOLATE_RATIONALE = (
    "Critical drift across several sources on one service, so rehearsing isolation shows "
    "the containment scope without touching the host."
)


def make_incident(
    severity: Severity = Severity.CRITICAL,
    *,
    incident_id: str = INCIDENT_ID,
    host: str = "host-1",
    service: str = "svc-a",
    evidence: tuple[str, ...] = ("proc-01", "net-01", "hb-01"),
) -> CorrelatedIncident:
    return CorrelatedIncident(
        incident_id=incident_id,
        title=f"Correlated {severity.value} drift on {service}",
        severity=severity,
        start_time=T0,
        end_time=END,
        host_id=host,
        service_id=service,
        process_id="pid-1",
        evidence_event_ids=list(evidence),
        alert_ids=["alert-1"],
        explanation="Probable sequence (correlated, not proven): hand-built test incident.",
    )


def make_event(event_id: str, host: str, service: str) -> NormalizedEvent:
    return NormalizedEvent(
        event_id=event_id,
        event_type=EventType.PROCESS,
        source="process-collector",
        timestamp=T0,
        host_id=host,
        service_id=service,
        process_id="pid-1",
    )


def make_environment(target: SimulatedService | None = None) -> SimulatedEnvironment:
    """Target ``(host-1, svc-a)`` plus two bystander entries that must never change."""
    target = target or SimulatedService(
        host_id="host-1", service_id="svc-a", state=ServiceState.DEGRADED
    )
    return SimulatedEnvironment(
        services=(
            SimulatedService(host_id="host-2", service_id="svc-a", state=ServiceState.HEALTHY),
            target,
            SimulatedService(host_id="host-1", service_id="svc-b", state=ServiceState.HEALTHY),
        )
    )


def proposed(action_type: ActionType) -> ContainmentAction:
    """Return the default-table proposal of ``action_type`` for a CRITICAL incident."""
    actions = recommend_actions(make_incident(), ALL_TYPES)
    return {action.action_type: action for action in actions}[action_type]


def decision(approved: bool = True, actor: str = "local-operator") -> ApprovalDecision:
    return ApprovalDecision(actor=actor, approved=approved, decided_at=DECIDED_AT)


def approved_action(action_type: ActionType) -> ContainmentAction:
    return decide(proposed(action_type), decision())


def action_types(actions: Iterable[ContainmentAction]) -> list[ActionType]:
    return [action.action_type for action in actions]


def assert_message_names(error: pytest.ExceptionInfo[BaseException], *names: str) -> None:
    message = str(error.value)
    for name in names:
        assert name in message, f"{name!r} not in {message!r}"


# ---- rule table ------------------------------------------------------------


def test_default_rule_table_contents_and_order() -> None:
    """Validates: Requirements 3.1, 3.2."""
    assert isinstance(DEFAULT_POLICY_RULES, tuple)
    assert [
        (r.rule_id, r.severities, r.required_event_types, r.action_type, r.rationale)
        for r in DEFAULT_POLICY_RULES
    ] == [
        (
            "PR-PRESERVE-EVIDENCE",
            frozenset({Severity.HIGH, Severity.CRITICAL}),
            frozenset(),
            ActionType.PRESERVE_EVIDENCE,
            PRESERVE_RATIONALE,
        ),
        (
            "PR-PAUSE-INGESTION",
            frozenset({Severity.HIGH, Severity.CRITICAL}),
            frozenset({EventType.NETWORK}),
            ActionType.PAUSE_INGESTION,
            PAUSE_RATIONALE,
        ),
        (
            "PR-ISOLATE-SERVICE",
            frozenset({Severity.CRITICAL}),
            frozenset(),
            ActionType.ISOLATE_SERVICE,
            ISOLATE_RATIONALE,
        ),
    ]


def test_policy_rules_are_frozen() -> None:
    """Validates: Requirements 3.1."""
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_POLICY_RULES[0].rule_id = "PR-OTHER"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("rule_id", "severities", "rationale", "expected_name"),
    [
        ("", frozenset({Severity.HIGH}), "Keep evidence.", "preserve_evidence"),
        ("   ", frozenset({Severity.HIGH}), "Keep evidence.", "preserve_evidence"),
        ("PR-NO-SEVERITY", frozenset(), "Keep evidence.", "PR-NO-SEVERITY"),
        ("PR-NO-RATIONALE", frozenset({Severity.HIGH}), "", "PR-NO-RATIONALE"),
        ("PR-BLANK-RATIONALE", frozenset({Severity.HIGH}), "  ", "PR-BLANK-RATIONALE"),
    ],
)
def test_invalid_policy_rule_raises_naming_the_rule(
    rule_id: str, severities: frozenset[Severity], rationale: str, expected_name: str
) -> None:
    """Validates: Requirements 3.6."""
    with pytest.raises(ValueError) as excinfo:
        PolicyRule(
            rule_id=rule_id,
            severities=severities,
            required_event_types=frozenset(),
            action_type=ActionType.PRESERVE_EVIDENCE,
            rationale=rationale,
        )
    assert_message_names(excinfo, "Policy rule", expected_name)


# ---- recommendations -------------------------------------------------------


@pytest.mark.parametrize(
    ("severity", "evidence_types", "expected"),
    [
        (
            Severity.CRITICAL,
            ALL_TYPES,
            [ActionType.PRESERVE_EVIDENCE, ActionType.PAUSE_INGESTION, ActionType.ISOLATE_SERVICE],
        ),
        (
            Severity.CRITICAL,
            (EventType.PROCESS, EventType.HEARTBEAT),
            [ActionType.PRESERVE_EVIDENCE, ActionType.ISOLATE_SERVICE],
        ),
        (
            Severity.HIGH,
            (EventType.NETWORK, EventType.PROCESS),
            [ActionType.PRESERVE_EVIDENCE, ActionType.PAUSE_INGESTION],
        ),
        (
            Severity.HIGH,
            (EventType.HEARTBEAT, EventType.NETWORK),
            [ActionType.PRESERVE_EVIDENCE, ActionType.PAUSE_INGESTION],
        ),
        (
            Severity.HIGH,
            (EventType.PROCESS, EventType.HEARTBEAT),
            [ActionType.PRESERVE_EVIDENCE],
        ),
        (Severity.WARNING, ALL_TYPES, []),
    ],
)
def test_recommendation_table_rows(
    severity: Severity, evidence_types: tuple[EventType, ...], expected: list[ActionType]
) -> None:
    """Validates: Requirements 3.2, 3.3."""
    actions = recommend_actions(make_incident(severity), evidence_types)
    assert isinstance(actions, tuple)
    assert action_types(actions) == expected


def test_recommended_action_fields_and_audit_details() -> None:
    """Validates: Requirements 3.4, 3.5, 4.13."""
    incident = make_incident()
    actions = recommend_actions(incident, ALL_TYPES)
    rules = {rule.action_type: rule for rule in DEFAULT_POLICY_RULES}

    for action in actions:
        rule = rules[action.action_type]
        assert action.action_id == f"ACT-{INCIDENT_ID}-{action.action_type.value}"
        assert action.incident_id == INCIDENT_ID
        assert action.status == ActionStatus.PROPOSED
        assert action.mode == "simulation"
        assert action.created_at == incident.end_time
        assert action.executed_at is None
        assert action.outcome is None
        assert action.requested_by == POLICY_ACTOR == "stitchguard-policy"
        assert action.rationale == rule.rationale
        assert action.audit_details == {
            "policy_rule_id": rule.rule_id,
            "target_host_id": "host-1",
            "target_service_id": "svc-a",
            "evidence_count": 3,
            "simulation_only": True,
        }

    assert [action.action_id for action in actions] == [
        f"ACT-{INCIDENT_ID}-preserve_evidence",
        f"ACT-{INCIDENT_ID}-pause_ingestion",
        f"ACT-{INCIDENT_ID}-isolate_service",
    ]
    # Equal input gives equal output, whatever the order or iterable of evidence types.
    assert recommend_actions(incident, iter(reversed(ALL_TYPES))) == actions
    assert recommend_actions(incident, list(ALL_TYPES) * 2) == actions


def test_custom_table_keeps_the_first_action_of_each_type() -> None:
    """Validates: Requirements 3.1, 3.3."""
    rules = (
        PolicyRule(
            rule_id="PR-ISOLATE-NEEDS-NETWORK",
            severities=frozenset({Severity.HIGH}),
            required_event_types=frozenset({EventType.NETWORK}),
            action_type=ActionType.ISOLATE_SERVICE,
            rationale="Isolation rehearsal when network drift is present.",
        ),
        PolicyRule(
            rule_id="PR-PRESERVE-FIRST",
            severities=frozenset({Severity.HIGH}),
            required_event_types=frozenset(),
            action_type=ActionType.PRESERVE_EVIDENCE,
            rationale="First preserve rule.",
        ),
        PolicyRule(
            rule_id="PR-PRESERVE-SECOND",
            severities=frozenset({Severity.HIGH}),
            required_event_types=frozenset(),
            action_type=ActionType.PRESERVE_EVIDENCE,
            rationale="Second preserve rule.",
        ),
        PolicyRule(
            rule_id="PR-ISOLATE-FALLBACK",
            severities=frozenset({Severity.HIGH}),
            required_event_types=frozenset(),
            action_type=ActionType.ISOLATE_SERVICE,
            rationale="Fallback isolation rehearsal.",
        ),
    )
    incident = make_incident(Severity.HIGH)

    with_network = recommend_actions(incident, ALL_TYPES, rules=rules)
    assert [(a.action_type, a.audit_details["policy_rule_id"]) for a in with_network] == [
        (ActionType.ISOLATE_SERVICE, "PR-ISOLATE-NEEDS-NETWORK"),
        (ActionType.PRESERVE_EVIDENCE, "PR-PRESERVE-FIRST"),
    ]
    assert with_network[1].rationale == "First preserve rule."

    # A rule that does not match does not claim its action type.
    without_network = recommend_actions(incident, (EventType.PROCESS,), rules=rules)
    assert [(a.action_type, a.audit_details["policy_rule_id"]) for a in without_network] == [
        (ActionType.PRESERVE_EVIDENCE, "PR-PRESERVE-FIRST"),
        (ActionType.ISOLATE_SERVICE, "PR-ISOLATE-FALLBACK"),
    ]


# ---- initial environment ---------------------------------------------------


def test_initial_environment_marks_targeted_services_degraded() -> None:
    """Validates: Requirements 4.1, 4.2."""
    events = [
        make_event("e1", "host-2", "svc-a"),
        make_event("e2", "host-1", "svc-b"),
        make_event("e3", "host-1", "svc-a"),
        make_event("e4", "host-1", "svc-b"),
    ]
    incidents = [
        make_incident(service="svc-b"),
        make_incident(incident_id="INC-elsewhere", host="host-9", service="svc-z"),
    ]
    environment = initial_environment(events, incidents)

    assert [
        (s.host_id, s.service_id, s.state, s.ingestion_paused, s.evidence_preserved)
        for s in environment.services
    ] == [
        ("host-1", "svc-a", ServiceState.HEALTHY, False, False),
        ("host-1", "svc-b", ServiceState.DEGRADED, False, False),
        ("host-2", "svc-a", ServiceState.HEALTHY, False, False),
    ]
    assert initial_environment(list(reversed(events)), incidents) == environment


def test_initial_environment_without_events_or_incidents() -> None:
    """Validates: Requirements 4.2."""
    assert initial_environment([], [make_incident()]).services == ()
    environment = initial_environment([make_event("e1", "host-1", "svc-a")], [])
    assert [s.state for s in environment.services] == [ServiceState.HEALTHY]


# ---- simulation effects ----------------------------------------------------


EFFECTS = [
    (
        ActionType.ISOLATE_SERVICE,
        {"state": ServiceState.ISOLATED},
        "isolated",
    ),
    (
        ActionType.PAUSE_INGESTION,
        {"ingestion_paused": True},
        "ingestion paused",
    ),
    (
        ActionType.PRESERVE_EVIDENCE,
        {"evidence_preserved": True},
        "evidence preserved",
    ),
]


@pytest.mark.parametrize(("action_type", "change", "label"), EFFECTS)
def test_simulation_changes_only_the_target_entry(
    action_type: ActionType, change: dict[str, object], label: str
) -> None:
    """Validates: Requirements 4.7, 4.8, 4.10, 4.13."""
    environment = make_environment()
    action = approved_action(action_type)
    record = simulate(action, environment, executed_at=REPLAY_TIME)

    assert record.before == environment
    target = environment.get("host-1", "svc-a")
    assert target is not None
    expected_target = SimulatedService.model_validate({**target.model_dump(), **change})
    assert record.after.get("host-1", "svc-a") == expected_target
    assert record.after.services == tuple(
        expected_target if service.key == target.key else service
        for service in environment.services
    )

    simulated = record.action
    assert simulated.status == ActionStatus.SIMULATED
    assert simulated.executed_at == REPLAY_TIME
    assert simulated.created_at == action.created_at
    assert simulated.audit_details == action.audit_details
    assert simulated.outcome == (
        f"SIMULATION ONLY: svc-a marked {label} in the in-app model. {NO_HOST_CHANGE}"
    )


@pytest.mark.parametrize(("action_type", "change", "label"), EFFECTS)
def test_effect_already_present_leaves_the_environment_unchanged(
    action_type: ActionType, change: dict[str, object], label: str
) -> None:
    """Validates: Requirements 4.9, 4.10."""
    target = SimulatedService.model_validate(
        {"host_id": "host-1", "service_id": "svc-a", "state": ServiceState.DEGRADED, **change}
    )
    environment = make_environment(target)
    record = simulate(approved_action(action_type), environment, executed_at=REPLAY_TIME)

    assert record.after == record.before == environment
    assert record.action.status == ActionStatus.SIMULATED
    assert record.action.outcome is not None
    assert "already" in record.action.outcome
    assert record.action.outcome == (
        f"SIMULATION ONLY: svc-a already marked {label} in the in-app model; "
        f"no change recorded. {NO_HOST_CHANGE}"
    )


@pytest.mark.parametrize("already_present", [False, True])
@pytest.mark.parametrize(("action_type", "change", "label"), EFFECTS)
def test_outcome_wording_is_simulation_only(
    action_type: ActionType, change: dict[str, object], label: str, already_present: bool
) -> None:
    """Validates: Requirements 4.10."""
    target = SimulatedService.model_validate(
        {
            "host_id": "host-1",
            "service_id": "svc-a",
            "state": ServiceState.DEGRADED,
            **(change if already_present else {}),
        }
    )
    record = simulate(approved_action(action_type), make_environment(target), executed_at=END)
    outcome = record.action.outcome
    assert outcome is not None
    assert SIMULATION_PREFIX == "SIMULATION ONLY: "
    assert outcome.startswith(SIMULATION_PREFIX)
    assert f"marked {label}" in outcome
    assert outcome.endswith(NO_HOST_CHANGE)
    for word in ("contained", "terminated", "blocked", "killed"):
        assert word not in outcome.lower()


# ---- approval decisions ----------------------------------------------------


def test_approving_decision_records_actor_and_decision_time() -> None:
    """Validates: Requirements 4.3, 4.13."""
    action = proposed(ActionType.ISOLATE_SERVICE)
    approved = decide(action, decision(actor="alice"))

    assert approved.status == ActionStatus.APPROVED
    assert approved.audit_details == {
        **action.audit_details,
        "approved_by": "alice",
        "approval_decided_at": "2027-01-02T03:04:05+00:00",
    }
    assert "rejected_by" not in approved.audit_details
    assert approved.created_at == action.created_at
    assert approved.executed_at is None
    # The input action is a value and stays proposed.
    assert action.status == ActionStatus.PROPOSED
    assert "approved_by" not in action.audit_details


def test_rejecting_decision_records_actor_and_decision_time() -> None:
    """Validates: Requirements 4.4, 4.13."""
    action = proposed(ActionType.PAUSE_INGESTION)
    rejected = decide(action, decision(approved=False, actor="bob"))

    assert rejected.status == ActionStatus.REJECTED
    assert rejected.audit_details == {
        **action.audit_details,
        "rejected_by": "bob",
        "approval_decided_at": DECIDED_AT.isoformat(),
    }
    assert "approved_by" not in rejected.audit_details
    assert rejected.executed_at is None


def _action_in_status(status: ActionStatus) -> ContainmentAction:
    action = proposed(ActionType.PRESERVE_EVIDENCE)
    if status == ActionStatus.PROPOSED:
        return action
    if status == ActionStatus.REJECTED:
        return decide(action, decision(approved=False))
    approved = decide(action, decision())
    if status == ActionStatus.APPROVED:
        return approved
    return simulate(approved, make_environment(), executed_at=REPLAY_TIME).action


@pytest.mark.parametrize(
    "status", [ActionStatus.APPROVED, ActionStatus.REJECTED, ActionStatus.SIMULATED]
)
@pytest.mark.parametrize("approve", [True, False])
def test_decision_on_a_non_proposed_action_raises(status: ActionStatus, approve: bool) -> None:
    """Validates: Requirements 4.5."""
    action = _action_in_status(status)
    assert action.status == status
    with pytest.raises(InvalidTransitionError) as excinfo:
        decide(action, decision(approved=approve))
    assert_message_names(excinfo, action.action_id, status.value, "expected proposed")


# ---- approval-required refusals --------------------------------------------


@pytest.mark.parametrize(
    "status", [ActionStatus.PROPOSED, ActionStatus.REJECTED, ActionStatus.SIMULATED]
)
def test_simulate_without_approval_raises_and_leaves_environment_unchanged(
    status: ActionStatus,
) -> None:
    """Validates: Requirements 4.6."""
    action = _action_in_status(status)
    environment = make_environment()
    snapshot = environment.model_dump()

    with pytest.raises(ApprovalRequiredError) as excinfo:
        simulate(action, environment, executed_at=REPLAY_TIME)
    assert_message_names(excinfo, action.action_id, "requires approval", status.value)
    assert environment.model_dump() == snapshot
    assert environment == make_environment()


def test_approve_and_simulate_refuses_a_non_approving_decision() -> None:
    """Validates: Requirements 4.6, 4.12."""
    action = proposed(ActionType.ISOLATE_SERVICE)
    environment = make_environment()
    snapshot = environment.model_dump()

    with pytest.raises(ApprovalRequiredError) as excinfo:
        approve_and_simulate(
            action, environment, decision(approved=False), executed_at=REPLAY_TIME
        )
    assert_message_names(excinfo, action.action_id)
    assert environment.model_dump() == snapshot
    assert action.status == ActionStatus.PROPOSED


def test_approve_and_simulate_approves_then_simulates() -> None:
    """Validates: Requirements 4.3, 4.7, 4.12."""
    action = proposed(ActionType.ISOLATE_SERVICE)
    environment = make_environment()
    approved, record = approve_and_simulate(
        action, environment, decision(actor="carol"), executed_at=REPLAY_TIME
    )

    assert approved == decide(action, decision(actor="carol"))
    assert approved.status == ActionStatus.APPROVED
    assert record.before == environment
    assert record.action.status == ActionStatus.SIMULATED
    assert record.action.audit_details["approved_by"] == "carol"
    assert record.action.executed_at == REPLAY_TIME
    target = record.after.get("host-1", "svc-a")
    assert target is not None and target.state == ServiceState.ISOLATED


def test_approve_and_simulate_on_a_non_proposed_action_raises() -> None:
    """Validates: Requirements 4.5, 4.12."""
    action = _action_in_status(ActionStatus.REJECTED)
    with pytest.raises(InvalidTransitionError):
        approve_and_simulate(action, make_environment(), decision(), executed_at=REPLAY_TIME)


# ---- executed_at and target checks -----------------------------------------


@pytest.mark.parametrize(
    "executed_at",
    [
        END - timedelta(seconds=1),
        END.replace(tzinfo=None),
        END.astimezone(timezone(timedelta(hours=2))),
    ],
    ids=["before-created-at", "naive", "non-utc-offset"],
)
def test_invalid_execution_time_raises_naming_the_action(executed_at: datetime) -> None:
    """Validates: Requirements 4.11, 4.13."""
    action = approved_action(ActionType.PRESERVE_EVIDENCE)
    environment = make_environment()
    with pytest.raises(ValueError) as excinfo:
        simulate(action, environment, executed_at=executed_at)
    assert_message_names(excinfo, action.action_id, "executed_at")
    assert environment == make_environment()


def test_execution_time_equal_to_created_at_is_accepted() -> None:
    """Validates: Requirements 4.11, 4.13."""
    action = approved_action(ActionType.PRESERVE_EVIDENCE)
    record = simulate(action, make_environment(), executed_at=action.created_at)
    assert record.action.executed_at == action.created_at == END


def test_missing_target_entry_raises_naming_the_action() -> None:
    """Validates: Requirements 4.11."""
    action = approved_action(ActionType.ISOLATE_SERVICE)
    environment = SimulatedEnvironment(
        services=(
            SimulatedService(host_id="host-1", service_id="svc-b", state=ServiceState.HEALTHY),
        )
    )
    with pytest.raises(ValueError) as excinfo:
        simulate(action, environment, executed_at=REPLAY_TIME)
    assert_message_names(excinfo, action.action_id, "host-1", "svc-a")


def test_approve_and_simulate_propagates_simulate_checks() -> None:
    """Validates: Requirements 4.11, 4.12."""
    action = proposed(ActionType.PAUSE_INGESTION)
    with pytest.raises(ValueError) as excinfo:
        approve_and_simulate(
            action, SimulatedEnvironment(), decision(), executed_at=REPLAY_TIME
        )
    assert_message_names(excinfo, action.action_id)


# ---- re-applying session simulations ---------------------------------------


def simulated_action(action_type: ActionType) -> ContainmentAction:
    """Return the ``simulated`` action produced by ``simulate`` for ``action_type``."""
    record = simulate(approved_action(action_type), make_environment(), executed_at=REPLAY_TIME)
    return record.action


@pytest.mark.parametrize(("action_type", "change", "label"), EFFECTS)
def test_reapply_applies_each_effect_to_the_target_only(
    action_type: ActionType, change: dict[str, object], label: str
) -> None:
    """Validates: Requirements 14.12, 4.8."""
    environment = make_environment()
    action = simulated_action(action_type)
    result = reapply_simulations(environment, [action])

    # Same result as the original simulation on the same starting environment.
    assert result == simulate(
        approved_action(action_type), environment, executed_at=REPLAY_TIME
    ).after
    target = environment.get("host-1", "svc-a")
    assert target is not None
    expected = SimulatedService.model_validate({**target.model_dump(), **change})
    assert result.services == tuple(
        expected if service.key == target.key else service for service in environment.services
    )
    assert environment == make_environment()


def test_reapply_applies_effects_in_order_and_accumulates() -> None:
    """Validates: Requirements 14.12."""
    actions = [
        simulated_action(ActionType.PRESERVE_EVIDENCE),
        simulated_action(ActionType.PAUSE_INGESTION),
        simulated_action(ActionType.ISOLATE_SERVICE),
    ]
    result = reapply_simulations(make_environment(), actions)
    target = result.get("host-1", "svc-a")
    assert target == SimulatedService(
        host_id="host-1",
        service_id="svc-a",
        state=ServiceState.ISOLATED,
        ingestion_paused=True,
        evidence_preserved=True,
    )
    # Applying the same sequence step by step gives the same value.
    stepwise = make_environment()
    for action in actions:
        stepwise = reapply_simulations(stepwise, [action])
    assert stepwise == result
    assert reapply_simulations(make_environment(), ()) == make_environment()


@pytest.mark.parametrize(("action_type", "change", "label"), EFFECTS)
def test_reapply_already_present_effect_is_a_no_op(
    action_type: ActionType, change: dict[str, object], label: str
) -> None:
    """Validates: Requirements 14.12, 4.9."""
    target = SimulatedService.model_validate(
        {"host_id": "host-1", "service_id": "svc-a", "state": ServiceState.DEGRADED, **change}
    )
    environment = make_environment(target)
    action = simulated_action(action_type)
    assert reapply_simulations(environment, [action, action]) == environment


def test_reapply_skips_an_action_whose_target_is_absent() -> None:
    """Validates: Requirements 14.12."""
    environment = SimulatedEnvironment(
        services=(
            SimulatedService(host_id="host-1", service_id="svc-b", state=ServiceState.HEALTHY),
        )
    )
    actions = [
        simulated_action(ActionType.ISOLATE_SERVICE),
        simulated_action(ActionType.PRESERVE_EVIDENCE),
    ]
    assert reapply_simulations(environment, actions) == environment
    assert reapply_simulations(SimulatedEnvironment(), actions) == SimulatedEnvironment()


@pytest.mark.parametrize(
    "status", [ActionStatus.PROPOSED, ActionStatus.APPROVED, ActionStatus.REJECTED]
)
def test_reapply_refuses_a_non_simulated_action_before_applying_anything(
    status: ActionStatus,
) -> None:
    """Validates: Requirements 14.13, 4.6."""
    bad = _action_in_status(status)
    assert bad.status == status
    environment = make_environment()
    snapshot = environment.model_dump()
    # A valid simulated action comes first, so a partial application would be visible.
    actions = [simulated_action(ActionType.ISOLATE_SERVICE), bad]

    with pytest.raises(ApprovalRequiredError) as excinfo:
        reapply_simulations(environment, actions)
    assert_message_names(excinfo, bad.action_id, "requires approval", status.value)
    assert environment.model_dump() == snapshot


# ---- clock usage -----------------------------------------------------------


def test_policy_engine_source_reads_no_wall_clock() -> None:
    """Validates: Requirements 4.13."""
    source = POLICY_SOURCE.read_text(encoding="utf-8")
    for call in ("datetime.now", ".now(", "utcnow", "today("):
        assert call not in source, call
