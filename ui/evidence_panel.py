"""Evidence panel: what links the events of a revealed incident, and why.

The panel renders domain values from a ``ReplayFrame`` only. It never runs
detection or correlation and never changes a severity. It has three states:

- At least one Incident_Record revealed: an incident selector and the selected
  record's evidence (severity badge, ID, title, window, shared keys, rule IDs,
  probable sequence with each step's "T+S s" offset from the incident start,
  explanations, cross-lane links with Δt, and the alert table inside a
  collapsed "Alerts (N)" expander), ending with the always-visible
  "CORRELATED, NOT PROVEN" note. Any revealed isolated findings follow as
  amber cards.
- Only Isolated_Findings revealed: one amber "ISOLATED SIGNAL, NOT ESCALATED"
  card per finding with its event IDs, rule IDs and Isolated_Signal_Text. No
  incident card, no correlation explanations and no correlated note.
- Neither: a green "No correlated incident" card with the cursor position.

Every interpolated value goes through ``_esc`` (``html.escape``) before it
reaches ``unsafe_allow_html`` markup. Each markup string starts with a
``<div>`` and holds no blank line, so Markdown treats it as one raw HTML block
and applies no inline formatting to identifiers.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Literal

import streamlit as st

from core.event_schema import DriftAlert
from core.incident_builder import CrossLaneLink, IncidentRecord, IsolatedFinding, SequenceStep
from core.pipeline import ReplayFrame
from ui.replay_controls import format_utc
from ui.theme import badge_html

__all__ = [
    "CORRELATED_NOTE",
    "INCIDENT_SELECT_KEY",
    "ISOLATED_CARD_TITLE",
    "NO_INCIDENT_TITLE",
    "PANEL_KEY",
    "PanelState",
    "alert_rows",
    "alerts_expander_label",
    "finding_card_html",
    "incident_offset_text",
    "incident_summary_html",
    "link_text",
    "no_incident_card_html",
    "note_html",
    "panel_state",
    "render_evidence_panel",
    "select_record",
]

INCIDENT_SELECT_KEY = "sg_incident"
PANEL_KEY = "sg_panel_evidence"
CORRELATED_NOTE = (
    "CORRELATED, NOT PROVEN: shared keys and timing show a candidate relationship, "
    "not proof of origin."
)
ISOLATED_CARD_TITLE = "ISOLATED SIGNAL, NOT ESCALATED"
NO_INCIDENT_TITLE = "No correlated incident"

PanelState = Literal["incident", "isolated", "empty"]


# --------------------------------------------------------------------------- pure helpers


def _esc(value: object) -> str:
    """Escape a value for HTML and keep it on one line, so the raw HTML block stays intact."""
    return html.escape(str(value)).replace("\r", " ").replace("\n", " ")


def _chips(values: Iterable[str]) -> str:
    chips = "".join(f'<span class="sg-chip">{_esc(value)}</span>' for value in values)
    return chips or '<span class="sg-muted">none</span>'


def _chips_block(chips: str) -> str:
    return f'<div style="margin-top:.2rem">{chips}</div>'


def _section(label: str, body: str) -> str:
    return (
        '<div style="margin-top:.6rem">'
        f'<div class="sg-muted"><strong>{_esc(label)}</strong></div>{body}</div>'
    )


def _list(items: Sequence[str], *, ordered: bool = False, mono: bool = False) -> str:
    """Render already-escaped items as an HTML list."""
    if not items:
        return '<div class="sg-muted">none</div>'
    tag = "ol" if ordered else "ul"
    css = ' class="sg-mono"' if mono else ""
    rows = "".join(f"<li>{item}</li>" for item in items)
    return f'<{tag}{css} style="margin:.2rem 0 0 1.1rem;padding:0">{rows}</{tag}>'


def panel_state(frame: ReplayFrame) -> PanelState:
    """Return which panel state a frame shows: ``incident``, ``isolated`` or ``empty``."""
    if frame.incidents:
        return "incident"
    if frame.findings:
        return "isolated"
    return "empty"


def select_record(
    incidents: Sequence[IncidentRecord], incident_id: str | None
) -> IncidentRecord | None:
    """Return the record with ``incident_id``; the first record when it is not revealed.

    Returns ``None`` only when ``incidents`` is empty.
    """
    for record in incidents:
        if record.incident.incident_id == incident_id:
            return record
    return incidents[0] if incidents else None


def link_text(link: CrossLaneLink) -> str:
    """Return ``"earlier → later · Δt +S s"`` with S to one decimal (plain text, unescaped)."""
    return (
        f"{link.earlier_event_id} → {link.later_event_id} · Δt +{link.delta_seconds:.1f} s"
    )


def incident_offset_text(step: SequenceStep, start_time: datetime) -> str:
    """Return the Incident_Offset of ``step`` as ``"T+S s"``.

    S is ``step.first_seen - start_time`` in seconds, rounded to one decimal,
    with a trailing ".0" dropped: 17.0 s gives "T+17 s" and 4.5 s "T+4.5 s".
    It differs from ``step.offset_seconds``, which is measured from the
    previous step.
    """
    seconds = round((step.first_seen - start_time).total_seconds(), 1)
    # Same text as f"{seconds:g}" for incident windows (<= 300 s), without exponent notation.
    text = f"{int(seconds)}" if seconds.is_integer() else f"{seconds:.1f}"
    return f"T+{text} s"


def alerts_expander_label(record: IncidentRecord) -> str:
    """Return the alert expander title ``"Alerts (N)"`` for the record's alerts."""
    return f"Alerts ({len(record.alerts)})"


def alert_rows(alerts: Sequence[DriftAlert]) -> list[dict[str, object]]:
    """Return one table row per alert: alert ID, rule ID, observed, baseline and severity."""
    return [
        {
            "Alert ID": alert.alert_id,
            "Rule ID": alert.rule_id,
            "Observed": alert.observed_value,
            "Baseline": alert.baseline_value,
            "Severity": alert.severity.value.upper(),
        }
        for alert in alerts
    ]


def incident_summary_html(record: IncidentRecord) -> str:
    """Return the incident evidence markup (everything except the alert table and note)."""
    incident = record.incident
    correlation = record.correlation
    severity = incident.severity
    head = (
        f"<div>{badge_html(severity.value.upper(), severity)}"
        f'<span class="sg-mono">{_esc(incident.incident_id)}</span></div>'
        f'<div class="sg-card-title" style="margin-top:.4rem">{_esc(incident.title)}</div>'
        f'<div class="sg-mono sg-muted">{_esc(format_utc(incident.start_time))} → '
        f"{_esc(format_utc(incident.end_time))} · correlation window "
        f"{_esc(incident.correlation_window_seconds)} s</div>"
        f'<div class="sg-mono sg-muted">keyed to {_esc(incident.host_id)} / '
        f"{_esc(incident.service_id)} / {_esc(incident.process_id)}</div>"
    )
    shared = _chips(f"{item.key}={item.value}" for item in correlation.shared_keys)
    rules = _chips(correlation.rule_ids)
    steps = [
        f"{_esc(step.event_type.value)} · {_esc(step.first_event_id)} · "
        f"{_esc(format_utc(step.first_seen))} · "
        f"{_esc(incident_offset_text(step, incident.start_time))}"
        for step in record.sequence
    ]
    explanations = [_esc(text) for text in correlation.explanations]
    links = [
        f"{_esc(link_text(link))} "
        f'<span class="sg-muted">({_esc(link.earlier_type.value)} → '
        f"{_esc(link.later_type.value)})</span>"
        for link in record.cross_lane_links
    ]
    return (
        '<div class="sg-evidence">'
        + head
        + _section("Shared keys", _chips_block(shared))
        + _section("Rule IDs", _chips_block(rules))
        + _section(
            "Probable sequence (correlated, not proven)", _list(steps, ordered=True, mono=True)
        )
        + _section("Explanations", _list(explanations))
        + _section("Cross-lane links (Δt)", _list(links, mono=True))
        + "</div>"
    )


def note_html() -> str:
    """Return the visible "CORRELATED, NOT PROVEN" note."""
    return f'<div class="sg-note">{_esc(CORRELATED_NOTE)}</div>'


def finding_card_html(finding: IsolatedFinding) -> str:
    """Return the amber isolated-signal card for one finding.

    It shows the finding's event IDs, rule IDs and Isolated_Signal_Text only.
    Correlation explanations and the correlated note are never part of it.
    """
    return (
        '<div class="sg-card sg-card-amber">'
        f'<div class="sg-card-title">{_esc(ISOLATED_CARD_TITLE)}</div>'
        f"<div>{badge_html(finding.severity.value.upper(), finding.severity)}"
        f'<span class="sg-mono">{_esc(finding.finding_id)}</span></div>'
        f'<div class="sg-mono sg-muted" style="margin-top:.3rem">'
        f"{_esc(format_utc(finding.window_start))} → {_esc(format_utc(finding.window_end))}</div>"
        + _section("Event IDs", _chips_block(_chips(finding.event_ids)))
        + _section("Rule IDs", _chips_block(_chips(finding.rule_ids)))
        + f'<div style="margin-top:.6rem">{_esc(finding.explanation)}</div>'
        + "</div>"
    )


def no_incident_card_html(cursor: int, total: int) -> str:
    """Return the green "No correlated incident" card with the cursor position."""
    return (
        '<div class="sg-card sg-card-green">'
        f'<div class="sg-card-title">{_esc(NO_INCIDENT_TITLE)}</div>'
        f'<div class="sg-mono">event {_esc(cursor)} of {_esc(total)} revealed</div>'
        "</div>"
    )


# --------------------------------------------------------------------------- Streamlit wiring


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def _render_incident(incidents: Sequence[IncidentRecord]) -> IncidentRecord | None:
    """Render the selector and the selected incident's evidence; return the selection."""
    options = [record.incident.incident_id for record in incidents]
    state = st.session_state
    # Drop a selection left over from another scenario or cursor before the widget renders.
    if state.get(INCIDENT_SELECT_KEY) not in options:
        state.pop(INCIDENT_SELECT_KEY, None)
    selected_id = st.selectbox(
        "Incident",
        options,
        key=INCIDENT_SELECT_KEY,
        help="Revealed incidents, in start-time order.",
    )
    record = select_record(incidents, selected_id)
    if record is None:
        return None

    _html(incident_summary_html(record))
    with st.expander(alerts_expander_label(record), expanded=False):
        rows = alert_rows(record.alerts)
        if rows:
            st.dataframe(rows, hide_index=True)
        else:
            st.caption("No alert records were supplied for this incident.")
    # The note stays outside the expander so it is always visible.
    _html(note_html())
    return record


def _render_findings(findings: Sequence[IsolatedFinding]) -> None:
    for finding in findings:
        _html(finding_card_html(finding))


def render_evidence_panel(frame: ReplayFrame) -> IncidentRecord | None:
    """Render the evidence panel for ``frame`` and return the selected Incident_Record.

    Returns ``None`` when no incident is revealed (isolated-signal or
    no-incident state).
    """
    with st.container(key=PANEL_KEY):
        _html('<div class="sg-panel-title">Evidence</div>')
        state = panel_state(frame)
        if state == "empty":
            _html(no_incident_card_html(frame.cursor, frame.total))
            return None
        if state == "isolated":
            _render_findings(frame.findings)
            return None
        record = _render_incident(frame.incidents)
        _render_findings(frame.findings)
        return record
