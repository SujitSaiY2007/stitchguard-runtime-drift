"""Shared bounded Hypothesis strategies for the incident-autopsy-and-safe-response properties.

Exported strategies (reused by later property tests, for example the storage
round trip in ``tests/test_storage_properties.py``):

* ``safe_tokens``: identifier fragments over ``SAFE_ID_ALPHABET``.
* ``utc_times``, ``processing_times``, ``execution_times(after)``: bounded UTC instants.
* ``host_ids``, ``service_ids``, ``process_ids``, ``event_ids``, ``alert_ids``,
  ``actor_ids``: entity and actor identifiers.
* ``incidents(severities=...)``: valid ``CorrelatedIncident`` values.
* ``containment_actions(incident=None, statuses=...)``: valid ``ContainmentAction``
  values of any status. ``executed_at`` and ``outcome`` are set only when the
  status is ``simulated``.
* ``incidents_with_actions()``: one incident plus actions that reference it,
  including repeated ``action_id`` values (one per status change).
* ``evidence_type_sets`` and ``recommended_actions(incident, evidence_types)``:
  one proposed action produced by ``recommend_actions``.
* ``simulated_services``, ``simulated_environments()``,
  ``environments_with_target(host_id, service_id)``: ``SimulatedEnvironment`` values.
* ``environment_states()``: JSON-safe environment mappings, the before and after
  state form that storage records.
* ``approval_decisions(approved=None)``: ``ApprovalDecision`` values.

Conventions (as in ``tests/strategies_drift.py``): every property using these
strategies has ``@settings(max_examples=50)`` and a
``# Feature: incident-autopsy-and-safe-response, Property N: <text>`` comment, and
does not sleep, read the wall clock or suppress health checks.

Wording safety: every Forbidden_Wording form ("cause", "caused", "causes",
"causing", "root cause") and the word "correlated" contain the letter "c".
``SAFE_ID_ALPHABET`` has no "c", and generated fragments are joined to fixed
prefixes with "-", which is a word boundary. So no generated identifier can form
those words. The fixed ``title`` and ``explanation`` templates mirror the
incident builder's templates and contain no Forbidden_Wording.

All times derive from fixed reference instants and bounded offsets; nothing reads
the wall clock.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from hypothesis import strategies as st

from core.event_schema import (
    ActionStatus,
    ActionType,
    ContainmentAction,
    CorrelatedIncident,
    EventType,
    IncidentStatus,
    Severity,
)
from core.policy_engine import (
    DEFAULT_POLICY_RULES,
    POLICY_ACTOR,
    SIMULATION_PREFIX,
    ApprovalDecision,
    ServiceState,
    SimulatedEnvironment,
    SimulatedService,
    recommend_actions,
)
from tests.strategies_drift import BASE_TIME

# ------------------------------------------------------------------ bounds

SAFE_ID_ALPHABET = "abdefghijklmnopqrstuvwxyz0123456789"  # no "c"
MAX_TOKEN_SIZE = 8
MAX_TIME_OFFSET_MILLISECONDS = 7 * 24 * 3600 * 1000  # one week after BASE_TIME
MAX_EXECUTION_DELAY_MILLISECONDS = 3600 * 1000  # one hour after created_at
MAX_EVIDENCE_EVENTS = 6
MAX_ALERTS = 4
MAX_OTHER_SERVICES = 4
MAX_ACTIONS_PER_INCIDENT = 4
MAX_INCIDENT_WINDOW_SECONDS = 300  # CorrelatedIncident.correlation_window_seconds limit

PROCESSING_TIME_MIN = datetime(2024, 1, 1, 0, 0, 0)
PROCESSING_TIME_MAX = datetime(2030, 12, 31, 23, 59, 59)

INCIDENT_SEVERITIES: tuple[Severity, ...] = (Severity.HIGH, Severity.CRITICAL)
NON_APPROVED_STATUSES: tuple[ActionStatus, ...] = (
    ActionStatus.PROPOSED,
    ActionStatus.REJECTED,
    ActionStatus.SIMULATED,
)

_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
_NO_HOST_CHANGE = "No host, process, network or service was changed."
_RULE_BY_ACTION = {rule.action_type: rule for rule in DEFAULT_POLICY_RULES}  # one per type

# ------------------------------------------------------------------ primitives

safe_tokens = st.text(alphabet=SAFE_ID_ALPHABET, min_size=1, max_size=MAX_TOKEN_SIZE)

utc_times = st.integers(min_value=0, max_value=MAX_TIME_OFFSET_MILLISECONDS).map(
    lambda ms: BASE_TIME + timedelta(milliseconds=ms)
)

# Processing_Time for approval decisions: any UTC instant in a bounded range.
processing_times = st.datetimes(
    min_value=PROCESSING_TIME_MIN,
    max_value=PROCESSING_TIME_MAX,
    timezones=st.just(timezone.utc),
)


def execution_times(after: datetime) -> st.SearchStrategy[datetime]:
    """UTC instants at or up to one hour after ``after`` (a valid ``executed_at``)."""
    return st.integers(min_value=0, max_value=MAX_EXECUTION_DELAY_MILLISECONDS).map(
        lambda ms: after + timedelta(milliseconds=ms)
    )


# Small fixed pools make collisions (shared hosts and services) common; the
# generated tail widens the value space.
host_ids = st.one_of(
    st.sampled_from(("host-a", "host-b", "host-d")),
    safe_tokens.map(lambda token: f"host-{token}"),
)
service_ids = st.one_of(
    st.sampled_from(("svc-1", "svc-2", "svc-3")),
    safe_tokens.map(lambda token: f"svc-{token}"),
)
process_ids = st.one_of(
    st.sampled_from(("proc-1", "proc-2", "proc-3")),
    safe_tokens.map(lambda token: f"proc-{token}"),
)
event_ids = st.integers(min_value=0, max_value=99).map(lambda n: f"evt-{n}")
alert_ids = st.integers(min_value=0, max_value=99).map(lambda n: f"BL-alert-{n}:evt-{n}")
actor_ids = st.one_of(
    st.just("local-operator"),
    safe_tokens.map(lambda token: f"operator-{token}"),
)

audit_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-1_000_000, max_value=1_000_000),
    st.floats(min_value=-1_000_000.0, max_value=1_000_000.0, allow_nan=False, allow_infinity=False),
    safe_tokens,
)

evidence_type_sets = st.frozensets(st.sampled_from(tuple(EventType)), max_size=len(EventType))

# ------------------------------------------------------------------ incidents


@st.composite
def incidents(
    draw: st.DrawFn, severities: Sequence[Severity] = INCIDENT_SEVERITIES
) -> CorrelatedIncident:
    """Draw a valid incident with 2..MAX_EVIDENCE_EVENTS evidence IDs.

    The ID follows ``INC-{first_event_id}-{YYYYMMDDTHHMMSSZ}`` and the window fits
    ``correlation_window_seconds`` (at most 300 s).
    """
    severity = draw(st.sampled_from(tuple(severities)))
    service_id = draw(service_ids)
    start = draw(utc_times)
    window_seconds = draw(st.integers(min_value=1, max_value=MAX_INCIDENT_WINDOW_SECONDS))
    end = start + timedelta(
        milliseconds=draw(st.integers(min_value=0, max_value=window_seconds * 1000))
    )
    evidence = draw(
        st.lists(event_ids, min_size=2, max_size=MAX_EVIDENCE_EVENTS, unique=True)
    )
    source_count = draw(st.integers(min_value=2, max_value=len(EventType)))
    return CorrelatedIncident(
        incident_id=f"INC-{evidence[0]}-{start.strftime(_STAMP_FORMAT)}",
        title=f"Correlated {severity.value} drift on {service_id} across {source_count} sources",
        severity=severity,
        status=draw(st.sampled_from(tuple(IncidentStatus))),
        start_time=start,
        end_time=end,
        host_id=draw(host_ids),
        service_id=service_id,
        process_id=draw(process_ids),
        evidence_event_ids=evidence,
        alert_ids=draw(st.lists(alert_ids, max_size=MAX_ALERTS, unique=True)),
        correlation_window_seconds=window_seconds,
        explanation=(
            "Probable sequence (correlated, not proven): drift first observed at "
            f"{start.isoformat()} ({evidence[0]}); then drift at {end.isoformat()} "
            f"({evidence[-1]})."
        ),
    )


# ------------------------------------------------------------------ actions


@st.composite
def containment_actions(
    draw: st.DrawFn,
    incident: CorrelatedIncident | None = None,
    statuses: Sequence[ActionStatus] = tuple(ActionStatus),
) -> ContainmentAction:
    """Draw a valid simulation-only action for ``incident`` (drawn when omitted).

    Fields follow what the policy engine produces for the drawn status:
    ``approved_by`` or ``rejected_by`` with ``approval_decided_at`` after a
    decision, and ``executed_at`` plus a "SIMULATION ONLY: " outcome when
    ``simulated``. Up to two extra ``note-*`` audit entries vary the scalar types.
    """
    if incident is None:
        incident = draw(incidents())
    action_type = draw(st.sampled_from(tuple(ActionType)))
    status = draw(st.sampled_from(tuple(statuses)))
    rule = _RULE_BY_ACTION[action_type]
    audit_details: dict[str, object] = {
        "policy_rule_id": rule.rule_id,
        "target_host_id": incident.host_id,
        "target_service_id": incident.service_id,
        "evidence_count": len(incident.evidence_event_ids),
        "simulation_only": True,
    }
    if status in (ActionStatus.APPROVED, ActionStatus.SIMULATED):
        audit_details["approved_by"] = draw(actor_ids)
        audit_details["approval_decided_at"] = draw(processing_times).isoformat()
    elif status == ActionStatus.REJECTED:
        audit_details["rejected_by"] = draw(actor_ids)
        audit_details["approval_decided_at"] = draw(processing_times).isoformat()
    audit_details.update(
        draw(
            st.dictionaries(
                keys=safe_tokens.map(lambda token: f"note-{token}"),
                values=audit_scalars,
                max_size=2,
            )
        )
    )
    simulated = status == ActionStatus.SIMULATED
    return ContainmentAction(
        action_id=f"ACT-{incident.incident_id}-{action_type.value}",
        incident_id=incident.incident_id,
        action_type=action_type,
        status=status,
        created_at=incident.end_time,
        executed_at=draw(execution_times(incident.end_time)) if simulated else None,
        requested_by=draw(st.one_of(st.just(POLICY_ACTOR), actor_ids)),
        rationale=rule.rationale,
        outcome=(
            f"{SIMULATION_PREFIX}{incident.service_id} marked in the in-app model. "
            f"{_NO_HOST_CHANGE}"
            if simulated
            else None
        ),
        audit_details=audit_details,
    )


@st.composite
def incidents_with_actions(
    draw: st.DrawFn, max_actions: int = MAX_ACTIONS_PER_INCIDENT
) -> tuple[CorrelatedIncident, tuple[ContainmentAction, ...]]:
    """Draw an incident and 0..max_actions actions that reference it.

    Action IDs depend only on the incident and the action type, so repeated
    ``action_id`` values (an audit history of status changes) occur often.
    """
    incident = draw(incidents())
    actions = draw(st.lists(containment_actions(incident=incident), max_size=max_actions))
    return incident, tuple(actions)


def recommended_actions(
    incident: CorrelatedIncident, evidence_types: frozenset[EventType]
) -> st.SearchStrategy[ContainmentAction]:
    """One of the proposed actions ``recommend_actions`` returns for the incident.

    A HIGH or CRITICAL incident always matches PR-PRESERVE-EVIDENCE, so the
    recommendation tuple is never empty for ``incidents()`` values.
    """
    return st.sampled_from(recommend_actions(incident, evidence_types))


# ------------------------------------------------------------------ environments


def _services(
    hosts: st.SearchStrategy[str], services: st.SearchStrategy[str]
) -> st.SearchStrategy[SimulatedService]:
    return st.builds(
        SimulatedService,
        host_id=hosts,
        service_id=services,
        state=st.sampled_from(tuple(ServiceState)),
        ingestion_paused=st.booleans(),
        evidence_preserved=st.booleans(),
    )


simulated_services = _services(host_ids, service_ids)


@st.composite
def simulated_environments(
    draw: st.DrawFn, max_services: int = MAX_OTHER_SERVICES + 1
) -> SimulatedEnvironment:
    """Draw an environment with 0..max_services entries and unique keys."""
    services = draw(
        st.lists(simulated_services, max_size=max_services, unique_by=lambda item: item.key)
    )
    return SimulatedEnvironment(services=tuple(services))


@st.composite
def environments_with_target(
    draw: st.DrawFn,
    host_id: str,
    service_id: str,
    max_others: int = MAX_OTHER_SERVICES,
) -> SimulatedEnvironment:
    """Draw an environment that contains ``(host_id, service_id)``.

    The target entry has any state and flags, so the already-present case occurs.
    Other entries often share the target host or service, so a change to the
    wrong neighbour would be visible.
    """
    target = draw(_services(st.just(host_id), st.just(service_id)))
    others = draw(
        st.lists(
            _services(
                st.one_of(st.just(host_id), host_ids),
                st.one_of(st.just(service_id), service_ids),
            ),
            max_size=max_others,
            unique_by=lambda item: item.key,
        )
    )
    return SimulatedEnvironment(
        services=(target, *(service for service in others if service.key != target.key))
    )


def environment_states() -> st.SearchStrategy[dict[str, object]]:
    """JSON-safe ``SimulatedEnvironment`` mappings, as storage records them."""
    return simulated_environments().map(lambda env: env.model_dump(mode="json"))


# ------------------------------------------------------------------ decisions


@st.composite
def approval_decisions(draw: st.DrawFn, approved: bool | None = None) -> ApprovalDecision:
    """Draw a decision; ``approved`` fixes the outcome when given."""
    return ApprovalDecision(
        actor=draw(actor_ids),
        approved=draw(st.booleans()) if approved is None else approved,
        decided_at=draw(processing_times),
    )
