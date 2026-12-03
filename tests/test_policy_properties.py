"""Property test for approval-gated simulation (incident-autopsy-and-safe-response).

Each example draws a generated incident, one of the actions ``recommend_actions``
proposes for it, an environment that contains the action target (with neighbours
that share its host or service), a valid ``executed_at`` and one approving and
one rejecting decision. Non-approved actions are reached only through the real
transitions: the recommended action is ``proposed``, ``decide`` with the
rejecting decision gives ``rejected``, and ``approve_and_simulate`` gives a
``simulated`` action. The expected effect of each action type is restated here
from requirement 4.8 instead of reusing the engine's helpers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from core.event_schema import ActionStatus, ActionType, ContainmentAction, CorrelatedIncident
from core.policy_engine import (
    SIMULATION_PREFIX,
    ApprovalDecision,
    ApprovalRequiredError,
    InvalidTransitionError,
    ServiceState,
    SimulatedEnvironment,
    approve_and_simulate,
    decide,
    simulate,
)
from tests.strategies_autopsy import (
    approval_decisions,
    environments_with_target,
    evidence_type_sets,
    execution_times,
    incidents,
    recommended_actions,
)

# Requirement 4.8: the one SimulatedService field each action type changes.
_EXPECTED_EFFECT: dict[ActionType, tuple[str, object]] = {
    ActionType.ISOLATE_SERVICE: ("state", ServiceState.ISOLATED),
    ActionType.PAUSE_INGESTION: ("ingestion_paused", True),
    ActionType.PRESERVE_EVIDENCE: ("evidence_preserved", True),
}


@dataclass(frozen=True)
class _Case:
    incident: CorrelatedIncident
    action: ContainmentAction
    environment: SimulatedEnvironment
    executed_at: datetime
    approve: ApprovalDecision
    reject: ApprovalDecision


@st.composite
def _cases(draw: st.DrawFn) -> _Case:
    incident = draw(incidents())
    action = draw(recommended_actions(incident, draw(evidence_type_sets)))
    return _Case(
        incident=incident,
        action=action,
        environment=draw(environments_with_target(incident.host_id, incident.service_id)),
        executed_at=draw(execution_times(action.created_at)),
        approve=draw(approval_decisions(approved=True)),
        reject=draw(approval_decisions(approved=False)),
    )


def _without(action: ContainmentAction, *fields: str) -> dict[str, object]:
    """Dump ``action`` without the named fields, to compare everything else."""
    return action.model_dump(exclude=set(fields))


# Feature: incident-autopsy-and-safe-response, Property 2: No simulation without
# approval
@settings(max_examples=50)
@given(case=_cases())
def test_no_simulation_without_approval(case: _Case) -> None:
    """**Validates: Requirements 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.12, 13.3**"""
    action, environment = case.action, case.environment
    environment_before = environment.model_dump()
    action_before = action.model_dump()
    target_key = (
        action.audit_details["target_host_id"],
        action.audit_details["target_service_id"],
    )
    assert action.status == ActionStatus.PROPOSED
    assert target_key == (case.incident.host_id, case.incident.service_id)

    # 4.3: an approving decision gives `approved` with approved_by and decision time.
    approved = decide(action, case.approve)
    assert approved.status == ActionStatus.APPROVED
    assert approved.audit_details["approved_by"] == case.approve.actor
    assert approved.audit_details["approval_decided_at"] == case.approve.decided_at.isoformat()
    assert "rejected_by" not in approved.audit_details
    assert _without(approved, "status", "audit_details") == _without(
        action, "status", "audit_details"
    )

    # 4.4: a rejecting decision gives `rejected` with rejected_by and decision time.
    rejected = decide(action, case.reject)
    assert rejected.status == ActionStatus.REJECTED
    assert rejected.audit_details["rejected_by"] == case.reject.actor
    assert rejected.audit_details["approval_decided_at"] == case.reject.decided_at.isoformat()
    assert "approved_by" not in rejected.audit_details
    assert _without(rejected, "status", "audit_details") == _without(
        action, "status", "audit_details"
    )

    # 4.12: a non-approving decision never simulates and changes nothing.
    with pytest.raises(ApprovalRequiredError, match=re.escape(action.action_id)):
        approve_and_simulate(action, environment, case.reject, executed_at=case.executed_at)
    assert environment.model_dump() == environment_before
    assert action.model_dump() == action_before

    # 4.7, 4.8, 4.12: an approving decision simulates against the target entry only.
    approved_again, record = approve_and_simulate(
        action, environment, case.approve, executed_at=case.executed_at
    )
    assert approved_again == approved
    assert record.before == environment
    assert environment.model_dump() == environment_before
    assert record.action.status == ActionStatus.SIMULATED
    assert record.action.executed_at == case.executed_at
    assert record.action.outcome is not None
    assert record.action.outcome.startswith(SIMULATION_PREFIX)
    assert _without(record.action, "status", "executed_at", "outcome") == _without(
        approved, "status", "executed_at", "outcome"
    )
    before_by_key = {service.key: service for service in record.before.services}
    after_by_key = {service.key: service for service in record.after.services}
    assert after_by_key.keys() == before_by_key.keys()
    for key, service in before_by_key.items():
        if key != target_key:
            assert after_by_key[key] == service, key
    field_name, value = _EXPECTED_EFFECT[action.action_type]
    expected_target = before_by_key[target_key].model_copy(update={field_name: value})
    assert after_by_key[target_key] == expected_target
    assert simulate(approved, environment, executed_at=case.executed_at) == record

    # 4.6: every status other than `approved` is refused and the environment is unchanged.
    non_approved = {
        ActionStatus.PROPOSED: action,
        ActionStatus.REJECTED: rejected,
        ActionStatus.SIMULATED: record.action,
    }
    assert set(non_approved) == set(ActionStatus) - {ActionStatus.APPROVED}
    for status, candidate in non_approved.items():
        assert candidate.status == status
        with pytest.raises(ApprovalRequiredError, match=re.escape(candidate.action_id)):
            simulate(candidate, environment, executed_at=case.executed_at)
        assert environment.model_dump() == environment_before

    # 4.5: a decision on any non-proposed action is refused, naming the ID and status,
    # so approve_and_simulate cannot re-run a decided or simulated action either.
    for candidate in (approved, rejected, record.action):
        for decision in (case.approve, case.reject):
            with pytest.raises(InvalidTransitionError) as refused:
                decide(candidate, decision)
            assert candidate.action_id in str(refused.value)
            assert candidate.status.value in str(refused.value)
        with pytest.raises(InvalidTransitionError):
            approve_and_simulate(
                candidate, environment, case.approve, executed_at=case.executed_at
            )
        assert environment.model_dump() == environment_before
