"""Command-center dashboard: header, KPI row, live event stream and data-state notices.

Everything here renders values that ``core.pipeline`` already computed. The
module never runs detection or correlation and never changes a severity.

- ``render_header`` draws the product name, the REPLAY badge, the scenario
  select (key ``sg_scenario``), the per-source status for process, network and
  heartbeat, and the SIMULATION ONLY banner. It loads the selected scenario
  through an injected ``load`` callable, so the source status reflects the
  selection made in the same run.
- ``render_kpis`` shows five metrics for the Replay_Frame on screen.
- ``render_event_stream`` lists the revealed events, most recently revealed
  first, each with an OK / WARN / CRIT text badge.
- ``render_data_state`` shows the empty or degraded state messages.

Every interpolated value goes through ``html.escape`` before it reaches
``unsafe_allow_html`` markup, and each markup string holds no newline, so
Markdown treats it as one raw HTML block.
"""

from __future__ import annotations

import html
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import Literal

import streamlit as st

from core.event_schema import EventType, NormalizedEvent
from core.incident_builder import LANE_ORDER
from core.pipeline import AlertLevel, PipelineResult, ReplayFrame
from ui.replay_controls import format_utc
from ui.theme import badge_html

__all__ = [
    "ALERT_BADGES",
    "KPI_LABELS",
    "SCENARIO_KEY",
    "STREAM_HEIGHT",
    "SourceStatus",
    "data_state_messages",
    "default_scenario_index",
    "kpi_values",
    "metrics_text",
    "render_data_state",
    "render_event_stream",
    "render_header",
    "render_kpis",
    "simulation_banner_html",
    "source_status_html",
    "source_statuses",
    "stream_row_html",
    "stream_rows",
]

SCENARIO_KEY = "sg_scenario"
STREAM_HEIGHT = 520

SourceStatus = Literal["ACTIVE", "NO DATA", "DEGRADED"]
DataStateLevel = Literal["info", "warning"]

_STATUS_CLASSES: Mapping[SourceStatus, str] = MappingProxyType(
    {
        "ACTIVE": "sg-source-active",
        "NO DATA": "sg-source-nodata",
        "DEGRADED": "sg-source-degraded",
    }
)

ALERT_BADGES: Mapping[AlertLevel, tuple[str, str]] = MappingProxyType(
    {
        "none": ("OK", "healthy"),
        "warning": ("WARN", "warning"),
        "critical": ("CRIT", "critical"),
    }
)
"""Badge text and theme level per ``ReplayFrame.alert_level`` value. The text
carries the level, so colour is never the only signal."""

KPI_LABELS: tuple[str, ...] = (
    "EVENTS RECEIVED",
    "SOURCES REPRESENTED",
    "ACTIVE ALERTS",
    "INCIDENTS",
    "ISOLATED SIGNALS",
)


# --------------------------------------------------------------------------- pure helpers


def _esc(value: object) -> str:
    """Escape a value for HTML and keep it on one line, so the raw HTML block stays intact."""
    return html.escape(str(value)).replace("\r", " ").replace("\n", " ")


def source_statuses(result: PipelineResult) -> tuple[tuple[EventType, SourceStatus], ...]:
    """Return the header status of each lane, in lane order (process, network, heartbeat).

    ``NO DATA`` when the scenario has no valid event of that type. ``DEGRADED``
    when it has events of that type and the replay reported issues, or one of
    those events was excluded for an invalid metric value. ``ACTIVE`` otherwise.
    """
    types_by_id: dict[str, EventType] = {}
    for event in result.events:
        types_by_id.setdefault(event.event_id, event.event_type)
    present = set(types_by_id.values())
    invalid_types = {
        types_by_id[entry.event_id]
        for entry in result.report.invalid_events
        if entry.event_id in types_by_id
    }
    statuses: list[tuple[EventType, SourceStatus]] = []
    for lane in LANE_ORDER:
        status: SourceStatus
        if lane not in present:
            status = "NO DATA"
        elif result.issues or lane in invalid_types:
            status = "DEGRADED"
        else:
            status = "ACTIVE"
        statuses.append((lane, status))
    return tuple(statuses)


def source_status_html(statuses: Sequence[tuple[EventType, SourceStatus]]) -> str:
    """Return the per-source status line: ``● process ACTIVE`` and so on."""
    items = "".join(
        f'<div><span class="{_STATUS_CLASSES[status]}">●</span> '
        f"{_esc(lane.value)} <strong>{_esc(status)}</strong></div>"
        for lane, status in statuses
    )
    return f'<div class="sg-source-status">{items}</div>'


def _brand_html(subtitle: str) -> str:
    return (
        '<div><div class="sg-kicker">RUNTIME INTELLIGENCE / INCIDENT AUTOPSY</div>'
        '<div><span class="sg-title">STITCHGUARD</span> <span class="sg-mode">REPLAY</span></div>'
        + (f'<div class="sg-subtitle">{_esc(subtitle)}</div>' if subtitle else "")
        + "</div>"
    )


def simulation_banner_html() -> str:
    """Return the SIMULATION ONLY banner shown under the header."""
    return (
        '<div class="sg-banner"><span class="sg-sim-only">SIMULATION ONLY</span> '
        "<strong>LOCAL REPLAY</strong> · Synthetic JSONL fixtures · Containment actions are "
        "rehearsed in an in-app model; no host, process, network or service is changed. "
        "Correlated evidence is a hypothesis, not proof.</div>"
    )


def kpi_values(frame: ReplayFrame) -> tuple[tuple[str, int], ...]:
    """Return ``(label, value)`` for the five KPI metrics of ``frame``, in display order."""
    values = (
        len(frame.events),
        len(frame.sources),
        len(frame.alerts),
        len(frame.incidents),
        len(frame.findings),
    )
    return tuple(zip(KPI_LABELS, values, strict=True))


def metrics_text(event: NormalizedEvent) -> str:
    """Return the event measurements as sorted ``key=value`` pairs, or ``"no metrics"``."""
    if not event.metrics:
        return "no metrics"
    return " · ".join(f"{key}={value}" for key, value in sorted(event.metrics.items()))


def stream_row_html(event: NormalizedEvent, level: AlertLevel) -> str:
    """Return one event-stream row: lane tag, alert badge, UTC time, IDs and measurements."""
    label, badge_level = ALERT_BADGES[level]
    return (
        f'<div class="sg-stream-row sg-stream-row-{badge_level}">'
        f'<div><span class="sg-tag">{_esc(event.event_type.value)}</span>'
        f"{badge_html(label, badge_level)}"
        f'<span class="sg-mono sg-muted">{_esc(format_utc(event.timestamp))}</span></div>'
        f'<div class="sg-mono"><strong>{_esc(event.event_id)}</strong> '
        f'<span class="sg-muted">via {_esc(event.source)}</span></div>'
        f'<div class="sg-mono sg-muted">{_esc(event.host_id)} / {_esc(event.service_id)} / '
        f"{_esc(event.process_id)}</div>"
        f'<div class="sg-mono">{_esc(metrics_text(event))}</div>'
        "</div>"
    )


def stream_rows(frame: ReplayFrame) -> tuple[str, ...]:
    """Return the stream rows for ``frame``, the most recently revealed event first."""
    return tuple(
        stream_row_html(event, frame.alert_level(event.event_id))
        for event in reversed(frame.events)
    )


def default_scenario_index(options: Sequence[str], default: str | None) -> int:
    """Return the select index of ``default`` in ``options``, or 0 when it is absent or None."""
    if default is not None and default in options:
        return list(options).index(default)
    return 0


def data_state_messages(result: PipelineResult) -> tuple[tuple[DataStateLevel, str], ...]:
    """Return the empty and degraded state messages for a scenario, in display order."""
    messages: list[tuple[DataStateLevel, str]] = []
    if result.issues:
        count = len(result.issues)
        noun = "issue" if count == 1 else "issues"
        remaining = " Valid events are still analysed." if result.events else ""
        messages.append(
            (
                "warning",
                f"DEGRADED REPLAY: {count} replay {noun} in {result.source_name}.{remaining} "
                "See the Data quality tab.",
            )
        )
    invalid = len(result.report.invalid_events)
    if invalid:
        noun = "event was" if invalid == 1 else "events were"
        messages.append(
            (
                "warning",
                f"{invalid} {noun} excluded from analysis for invalid metric values. "
                "See the Data quality tab.",
            )
        )
    if not result.events:
        messages.append(
            (
                "info",
                "No valid events are available for this scenario, so there is nothing to replay.",
            )
        )
    return tuple(messages)


# --------------------------------------------------------------------------- Streamlit wiring


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def render_header(
    scenarios: Sequence[str],
    load: Callable[[str], PipelineResult],
    *,
    descriptions: Mapping[str, str] | None = None,
    subtitle: str = "",
    default: str | None = None,
) -> tuple[str, PipelineResult]:
    """Render the header and return the selected scenario name and its analysis.

    The header shows the product name, the REPLAY badge, the scenario select
    (key ``sg_scenario``), the per-source status and, below it, the SIMULATION
    ONLY banner. ``load`` turns a scenario name into a ``PipelineResult`` (the
    app passes the cached ``run_scenario``); any error it raises propagates.
    ``default`` is the scenario selected before the user picks one; when it is
    ``None`` or not listed, the first scenario is selected.

    Raises:
        ValueError: ``scenarios`` is empty.
    """
    options = list(scenarios)
    if not options:
        raise ValueError("render_header needs at least one scenario")
    default_index = default_scenario_index(options, default)
    with st.container(key="sg_panel_header"):
        brand_col, select_col, status_col = st.columns([4, 3, 3], vertical_alignment="center")
        with brand_col:
            _html(_brand_html(subtitle))
        with select_col:
            selected = st.selectbox(
                "Scenario",
                options,
                index=default_index,
                key=SCENARIO_KEY,
                help="Synthetic, version-controlled JSONL fixture to replay.",
            )
            scenario = str(selected) if selected is not None else options[0]
            if descriptions and scenario in descriptions:
                st.caption(descriptions[scenario])
        result = load(scenario)
        with status_col:
            _html(source_status_html(source_statuses(result)))
    _html(simulation_banner_html())
    return scenario, result


def render_data_state(result: PipelineResult) -> None:
    """Show the empty or degraded state messages for ``result``, if any."""
    for level, message in data_state_messages(result):
        if level == "warning":
            st.warning(message, icon=":material/warning:")
        else:
            st.info(message, icon=":material/info:")


def render_kpis(frame: ReplayFrame) -> None:
    """Render the KPI row for ``frame``: events, sources, alerts, incidents, isolated signals."""
    sources = ", ".join(lane.value for lane in frame.sources) or "none"
    helps = (
        f"Events revealed so far: {frame.cursor} of {frame.total}.",
        f"Signal sources among the revealed events: {sources}.",
        "Drift alerts whose events are all revealed.",
        "Correlated incidents (correlated, not proven) whose evidence is all revealed.",
        "Single-source signals shown as isolated, not escalated.",
    )
    with st.container(key="sg_kpis"):
        columns = st.columns(len(KPI_LABELS))
        for column, (label, value), help_text in zip(
            columns, kpi_values(frame), helps, strict=True
        ):
            column.metric(label, value, help=help_text)


def render_event_stream(frame: ReplayFrame) -> None:
    """Render the live event stream panel for ``frame``, most recently revealed first."""
    with st.container(key="sg_panel_stream"):
        _html(
            '<div class="sg-panel-title">Event stream '
            f'<span class="sg-muted sg-mono">· {_esc(len(frame.events))} revealed</span></div>'
        )
        if not frame.events:
            st.caption("No events revealed yet. Press Step, Reveal all or Auto-play.")
            return
        with st.container(height=STREAM_HEIGHT, key="sg_stream_rows"):
            _html("<div>" + "".join(stream_rows(frame)) + "</div>")
