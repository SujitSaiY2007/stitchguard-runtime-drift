"""Simulation-only playbook panel: recommendations, approval, rehearsal and audit.

The panel shows the proposed actions for the selected incident and lets an
operator approve or reject each one. Approval runs ``approve_and_simulate``
against the in-memory Simulated_Environment held in session state; nothing on
the host is touched. Recommendation logic stays in ``core.policy_engine``: the
panel only reads ``PipelineResult.recommendations_for`` and calls the decision
functions.

Clicks are handled in ``on_click`` callbacks, which Streamlit runs only for the
click that triggered the rerun, so a rerun without a click never simulates.
Each callback calls ``handle_approve`` or ``handle_reject``. Those functions
take the session state as a plain mapping, update it only after every policy
and storage call has succeeded, and otherwise store the error text under
``PLAYBOOK_ERROR_KEY`` for the next script run to show with ``st.error``.

Session-state keys used here:

- ``sg_environment``, ``sg_action_status``, ``sg_last_simulation``: defined in
  ``ui.replay_controls`` and reset there on scenario change.
- ``sg_operator``: the operator text input (default ``local-operator``).
- ``sg_playbook_error``: an error message from the last click, shown once.
"""

from __future__ import annotations

import html
from collections.abc import Callable, MutableMapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from core.event_schema import ActionStatus, ContainmentAction, CorrelatedIncident
from core.pipeline import PipelineResult, ReplayFrame, export_incident
from core.policy_engine import (
    ApprovalDecision,
    ApprovalRequiredError,
    InvalidTransitionError,
    SimulatedEnvironment,
    SimulationRecord,
    approve_and_simulate,
    decide,
)
from database.storage import AuditEntry, SQLiteStorage, StorageError
from ui.replay_controls import (
    ACTION_STATUS_KEY,
    CURSOR_KEY,
    ENVIRONMENT_KEY,
    LAST_SIMULATION_KEY,
    format_utc,
)

if TYPE_CHECKING:
    from core.incident_builder import IncidentRecord

__all__ = [
    "DEFAULT_OPERATOR",
    "OPERATOR_KEY",
    "PLAYBOOK_ERROR_KEY",
    "SIMULATION_ONLY",
    "Clock",
    "action_status",
    "audit_rows",
    "current_environment",
    "handle_approve",
    "handle_reject",
    "render_playbook",
    "simulation_rows",
    "utc_now",
]

OPERATOR_KEY = "sg_operator"
DEFAULT_OPERATOR = "local-operator"
PLAYBOOK_ERROR_KEY = "sg_playbook_error"
SIMULATION_ONLY = "SIMULATION ONLY"
OPERATOR_MAX_CHARS = 64

Clock = Callable[[], datetime]
SessionState = MutableMapping[str, Any]

_HANDLED_ERRORS = (StorageError, ApprovalRequiredError, ValueError)
"""Errors a click can raise. ``InvalidTransitionError`` and Pydantic validation
errors are ``ValueError`` subclasses."""

_NO_HOST_CHANGE = "No host, process, network or service is changed."


def utc_now() -> datetime:
    """Return the current UTC wall-clock time. Pass as ``clock`` from ``app.py``."""
    return datetime.now(UTC)


# --------------------------------------------------------------------------- state helpers


def _statuses(state: SessionState) -> dict[str, ActionStatus]:
    stored = state.get(ACTION_STATUS_KEY)
    return dict(stored) if isinstance(stored, dict) else {}


def action_status(state: SessionState, action: ContainmentAction) -> ActionStatus:
    """Return the session status of ``action``, falling back to its own status."""
    return ActionStatus(_statuses(state).get(action.action_id, action.status))


def current_environment(state: SessionState, result: PipelineResult) -> SimulatedEnvironment:
    """Return the session Simulated_Environment, or the scenario's initial one."""
    environment = state.get(ENVIRONMENT_KEY)
    if isinstance(environment, SimulatedEnvironment):
        return environment
    return result.initial_environment


def _operator(state: SessionState) -> str:
    return str(state.get(OPERATOR_KEY, DEFAULT_OPERATOR) or "").strip()


def _decision(state: SessionState, clock: Clock, *, approved: bool) -> ApprovalDecision:
    """Build the Approval_Decision from the operator input and the injected clock."""
    operator = _operator(state)
    if not operator:
        raise ValueError("enter an operator name before approving or rejecting an action")
    return ApprovalDecision(actor=operator, approved=approved, decided_at=clock())


def _require_proposed(state: SessionState, action: ContainmentAction) -> None:
    """Refuse a second decision on an action already decided in this session."""
    status = action_status(state, action)
    if status != ActionStatus.PROPOSED:
        raise InvalidTransitionError(
            f"action {action.action_id} is {status.value}, expected proposed"
        )


def _error_text(verb: str, action: ContainmentAction, exc: Exception) -> str:
    return (
        f"{verb} failed for {action.action_id}: {exc}. "
        "The simulated environment and action statuses are unchanged."
    )


# --------------------------------------------------------------------------- click handlers


def handle_approve(
    state: SessionState,
    *,
    result: PipelineResult,
    incident: CorrelatedIncident,
    action: ContainmentAction,
    storage: SQLiteStorage,
    clock: Clock,
    executed_at: datetime | None,
) -> SimulationRecord | None:
    """Approve and rehearse one proposed action, then record it in the audit store.

    Steps: build an approving decision from ``clock()`` (Processing_Time), call
    ``approve_and_simulate`` with the session environment and ``executed_at``
    (the Replay_Time), save the incident, record the approved action, then record
    the simulated action with the before and after environment as JSON. Session
    state (environment, action statuses, last simulation) changes only after all
    of these succeed.

    Returns:
        The Simulation_Record, or ``None`` when a step failed. On failure the
        error text is stored under ``PLAYBOOK_ERROR_KEY`` and nothing else in
        ``state`` changes.
    """
    state.pop(PLAYBOOK_ERROR_KEY, None)
    try:
        _require_proposed(state, action)
        decision = _decision(state, clock, approved=True)
        if executed_at is None:
            raise ValueError("no events are revealed, so there is no replay time to rehearse at")
        environment = current_environment(state, result)
        approved, record = approve_and_simulate(
            action, environment, decision, executed_at=executed_at
        )
        storage.save_incident(incident)
        storage.record_action(approved)
        storage.record_action(
            record.action,
            before_state=record.before.model_dump(mode="json"),
            after_state=record.after.model_dump(mode="json"),
        )
    except _HANDLED_ERRORS as exc:
        state[PLAYBOOK_ERROR_KEY] = _error_text("Approve and simulate", action, exc)
        return None
    state[ENVIRONMENT_KEY] = record.after
    state[ACTION_STATUS_KEY] = {**_statuses(state), action.action_id: record.action.status}
    state[LAST_SIMULATION_KEY] = record
    return record


def handle_reject(
    state: SessionState,
    *,
    incident: CorrelatedIncident,
    action: ContainmentAction,
    storage: SQLiteStorage,
    clock: Clock,
) -> ContainmentAction | None:
    """Reject one proposed action and record the rejection in the audit store.

    The Simulated_Environment is never changed. The action status in session
    state changes only after the incident is saved and the rejected action is
    recorded.

    Returns:
        The rejected action, or ``None`` when a step failed (the error text is
        stored under ``PLAYBOOK_ERROR_KEY``).
    """
    state.pop(PLAYBOOK_ERROR_KEY, None)
    try:
        _require_proposed(state, action)
        rejected = decide(action, _decision(state, clock, approved=False))
        storage.save_incident(incident)
        storage.record_action(rejected)
    except _HANDLED_ERRORS as exc:
        state[PLAYBOOK_ERROR_KEY] = _error_text("Reject", action, exc)
        return None
    state[ACTION_STATUS_KEY] = {**_statuses(state), action.action_id: rejected.status}
    return rejected


def _on_approve(
    result: PipelineResult,
    incident: CorrelatedIncident,
    action: ContainmentAction,
    storage: SQLiteStorage,
    clock: Clock,
    executed_at: datetime | None,
) -> None:
    handle_approve(
        st.session_state,
        result=result,
        incident=incident,
        action=action,
        storage=storage,
        clock=clock,
        executed_at=executed_at,
    )


def _on_reject(
    incident: CorrelatedIncident,
    action: ContainmentAction,
    storage: SQLiteStorage,
    clock: Clock,
) -> None:
    handle_reject(
        st.session_state, incident=incident, action=action, storage=storage, clock=clock
    )


# --------------------------------------------------------------------------- table rows


def _flag(value: bool) -> str:
    return "true" if value else "false"


def _target(action: ContainmentAction) -> tuple[str, str]:
    details = action.audit_details
    return str(details.get("target_host_id", "")), str(details.get("target_service_id", ""))


def simulation_rows(record: SimulationRecord) -> list[dict[str, str]]:
    """Return the before/after rows for the target service of one Simulation_Record."""
    host_id, service_id = _target(record.action)
    before = record.before.get(host_id, service_id)
    after = record.after.get(host_id, service_id)

    def cell(service: object, field: str) -> str:
        if service is None:
            return "-"
        value = getattr(service, field)
        return _flag(value) if isinstance(value, bool) else str(getattr(value, "value", value))

    return [
        {"Field": field, "Before": cell(before, field), "After (simulated)": cell(after, field)}
        for field in ("state", "ingestion_paused", "evidence_preserved")
    ]


def _actor(action: ContainmentAction) -> str:
    details = action.audit_details
    if action.status == ActionStatus.REJECTED:
        return str(details.get("rejected_by") or action.requested_by)
    if action.status in (ActionStatus.APPROVED, ActionStatus.SIMULATED):
        return str(details.get("approved_by") or action.requested_by)
    return action.requested_by


def audit_rows(entries: Sequence[AuditEntry]) -> list[dict[str, object]]:
    """Return one audit-history table row per stored entry, in storage order."""
    return [
        {
            "Sequence": entry.sequence,
            "Action ID": entry.action.action_id,
            "Action type": entry.action.action_type.value,
            "Status": entry.action.status.value,
            "Actor": _actor(entry.action),
            "Executed at (UTC)": (
                format_utc(entry.action.executed_at) if entry.action.executed_at else "-"
            ),
            "Outcome": entry.action.outcome or "-",
        }
        for entry in entries
    ]


# --------------------------------------------------------------------------- rendering


def _sim_tag() -> str:
    return f'<span class="sg-sim-only">{SIMULATION_ONLY}</span>'


def _keep_operator(state: SessionState) -> None:
    """Seed the operator input once and keep its value across runs without the widget.

    Re-assigning the key before the widget renders stops Streamlit from dropping
    it on runs where no incident is selected.
    """
    state[OPERATOR_KEY] = state.get(OPERATOR_KEY, DEFAULT_OPERATOR)


def _session_frame(result: PipelineResult, state: SessionState) -> ReplayFrame:
    return result.frame(int(state.get(CURSOR_KEY, len(result.events))))


def _render_title(incident_id: str | None) -> None:
    suffix = (
        f' <span class="sg-chip">{html.escape(incident_id)}</span>' if incident_id else ""
    )
    st.markdown(
        f'<div class="sg-panel-title">Playbook {_sim_tag()}{suffix}</div>',
        unsafe_allow_html=True,
    )


def _render_pending_error(state: SessionState) -> None:
    message = state.pop(PLAYBOOK_ERROR_KEY, None)
    if message:
        st.error(str(message))


def _render_no_recommendation(frame: ReplayFrame) -> None:
    if frame.findings:
        detail = (
            "The revealed signal is an isolated signal, not escalated, "
            "so no playbook action is proposed."
        )
    else:
        detail = "No incident is selected, so no playbook action is proposed."
    st.markdown(
        '<div class="sg-card"><div class="sg-card-title">No containment recommended</div>'
        f'<div class="sg-muted">{html.escape(detail)}</div></div>',
        unsafe_allow_html=True,
    )


def _action_card_html(
    action: ContainmentAction, status: ActionStatus, last: SimulationRecord | None
) -> str:
    host_id, service_id = _target(action)
    rule_id = str(action.audit_details.get("policy_rule_id", "-"))
    title = action.action_type.value.replace("_", " ").upper()
    parts = [
        f'<div class="sg-card-title">{html.escape(title)}</div>',
        f'<div>{_sim_tag()} <span class="sg-tag">{html.escape(status.value)}</span></div>',
        f'<div class="sg-mono sg-muted">{html.escape(action.action_id)}</div>',
        '<div><span class="sg-muted">Policy rule</span> '
        f'<span class="sg-chip">{html.escape(rule_id)}</span></div>',
        f"<p>{html.escape(action.rationale)}</p>",
        '<div><span class="sg-muted">Target (in-app model)</span> '
        f'<span class="sg-chip">{html.escape(host_id)}/{html.escape(service_id)}</span></div>',
    ]
    if status == ActionStatus.REJECTED:
        parts.append('<div class="sg-mono">Final status: REJECTED · not rehearsed</div>')
    elif status != ActionStatus.PROPOSED:
        parts.append(f'<div class="sg-mono">Final status: {html.escape(status.value.upper())}</div>')
        if last is not None and last.action.action_id == action.action_id and last.action.outcome:
            parts.append(f'<div class="sg-muted">{html.escape(last.action.outcome)}</div>')
    return "<div>" + "".join(parts) + "</div>"


def _render_action_card(
    index: int,
    action: ContainmentAction,
    *,
    state: SessionState,
    result: PipelineResult,
    incident: CorrelatedIncident,
    storage: SQLiteStorage,
    clock: Clock,
    executed_at: datetime | None,
) -> None:
    status = action_status(state, action)
    last = state.get(LAST_SIMULATION_KEY)
    last_record = last if isinstance(last, SimulationRecord) else None
    with st.container(key=f"sg_panel_action_{index}"):
        st.markdown(_action_card_html(action, status, last_record), unsafe_allow_html=True)
        if status != ActionStatus.PROPOSED:
            return
        ready = bool(_operator(state))
        approve_col, reject_col = st.columns(2)
        approve_col.button(
            "Approve and simulate",
            key=f"approve-{action.action_id}",
            type="primary",
            help=(
                f"{SIMULATION_ONLY}: records your approval, then rehearses this step in the "
                f"in-app model at the replay time. {_NO_HOST_CHANGE}"
            ),
            on_click=_on_approve,
            args=(result, incident, action, storage, clock, executed_at),
            disabled=not ready or executed_at is None,
        )
        reject_col.button(
            "Reject",
            key=f"reject-{action.action_id}",
            help=f"{SIMULATION_ONLY}: records a rejection. Nothing is rehearsed.",
            on_click=_on_reject,
            args=(incident, action, storage, clock),
            disabled=not ready,
        )


def _render_latest_simulation(state: SessionState) -> None:
    st.markdown(
        f'<div class="sg-panel-title">Before and after {_sim_tag()}</div>',
        unsafe_allow_html=True,
    )
    record = state.get(LAST_SIMULATION_KEY)
    if not isinstance(record, SimulationRecord):
        st.caption("No action has been rehearsed in this session.")
        return
    host_id, service_id = _target(record.action)
    executed = format_utc(record.action.executed_at) if record.action.executed_at else "-"
    st.markdown(
        f'<div class="sg-mono sg-muted">{html.escape(record.action.action_id)} · '
        f"{html.escape(host_id)}/{html.escape(service_id)} · replay time "
        f"{html.escape(executed)}</div>",
        unsafe_allow_html=True,
    )
    st.dataframe(pd.DataFrame(simulation_rows(record)), hide_index=True)
    if record.action.outcome:
        st.caption(record.action.outcome)


def _render_audit_history(storage: SQLiteStorage, incident_id: str) -> list[AuditEntry] | None:
    st.markdown(
        f'<div class="sg-panel-title">Audit history {_sim_tag()}</div>', unsafe_allow_html=True
    )
    try:
        entries = storage.list_actions(incident_id=incident_id)
    except StorageError as exc:
        st.error(f"Audit history could not be read: {exc}")
        return None
    if entries:
        st.dataframe(pd.DataFrame(audit_rows(entries)), hide_index=True)
    else:
        st.caption("No decisions recorded for this incident yet.")
    return entries


def _render_export(
    result: PipelineResult, incident_id: str, entries: Sequence[AuditEntry] | None
) -> None:
    audit = [entry.as_json() for entry in entries or ()]
    st.download_button(
        "Export incident JSON",
        data=export_incident(result, incident_id, audit),
        file_name=f"{incident_id}.json",
        mime="application/json",
        key=f"sg_export_{incident_id}",
        help=(
            "Incident, evidence events, alerts, recommendations and audit history as "
            "sorted-key JSON. Correlated, not proven; actions are simulation only."
        ),
    )
    if entries is None:
        st.caption("Audit history is unavailable, so the export holds no audit entries.")


def render_playbook(
    result: PipelineResult,
    record: IncidentRecord | None,
    storage: SQLiteStorage,
    *,
    clock: Clock,
    frame: ReplayFrame | None = None,
) -> None:
    """Render the playbook panel for the selected Incident_Record.

    Draws its own bordered panel (key ``sg_panel_playbook``). With no record it
    shows "No containment recommended". Otherwise it shows the operator input,
    one card per recommended action with "Approve and simulate" and "Reject"
    buttons while the action is proposed, the before/after table of the latest
    Simulation_Record, the audit history from ``storage`` and the
    "Export incident JSON" download.

    Args:
        result: The cached scenario analysis.
        record: The incident selected in the evidence panel, or ``None``.
        storage: An initialized audit store.
        clock: Returns the UTC decision time (Processing_Time) for a click.
        frame: The Replay_Frame on screen. Its ``replay_time`` is the execution
            time of a rehearsal. Defaults to the frame at the session cursor.
    """
    state = st.session_state
    _keep_operator(state)
    view = frame if frame is not None else _session_frame(result, state)
    incident = record.incident if record is not None else None

    with st.container(key="sg_panel_playbook"):
        _render_title(incident.incident_id if incident is not None else None)
        _render_pending_error(state)
        if incident is None:
            _render_no_recommendation(view)
            return

        actions = result.recommendations_for(incident.incident_id)
        st.text_input(
            "Operator",
            key=OPERATOR_KEY,
            max_chars=OPERATOR_MAX_CHARS,
            help="Name recorded as the approver or rejecter in the audit history.",
        )
        if not _operator(state):
            st.warning("Enter an operator name to approve or reject an action.")
        replay_time = view.replay_time
        replay_text = format_utc(replay_time) if replay_time is not None else "not set"
        st.caption(
            f"{SIMULATION_ONLY}: approval rehearses a step in the in-app model at replay time "
            f"{replay_text}. {_NO_HOST_CHANGE}"
        )

        if not actions:
            st.info("No containment recommended for this incident.")
        else:
            for index, column in enumerate(st.columns(len(actions))):
                with column:
                    _render_action_card(
                        index,
                        actions[index],
                        state=state,
                        result=result,
                        incident=incident,
                        storage=storage,
                        clock=clock,
                        executed_at=replay_time,
                    )

        simulation_col, audit_col = st.columns([2, 3])
        with simulation_col:
            _render_latest_simulation(state)
        with audit_col:
            entries = _render_audit_history(storage, incident.incident_id)
        _render_export(result, incident.incident_id, entries)
