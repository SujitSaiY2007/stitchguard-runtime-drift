"""Autopsy timeline: three signal lanes with dashed sutures between correlated events.

``build_autopsy_figure`` turns a ``ReplayFrame`` into a Plotly figure and calls no
Streamlit API. It draws only what the frame holds: one marker per revealed event
and one suture per link in ``frame.sutures``. The pipeline already limits those
links to pairs of revealed events inside one Correlation_Result, so this module
never decides which events are linked and cannot join events of two groups.

``render_autopsy_timeline`` shows that figure in a keyed StitchGuard panel with
the caption that sutures are correlated evidence, or an empty-state message when
no event is revealed.
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import NamedTuple

import plotly.graph_objects as go
import streamlit as st

from core.event_schema import NormalizedEvent
from core.incident_builder import LANE_ORDER, CrossLaneLink
from core.pipeline import AlertLevel, ReplayFrame
from ui.theme import (
    BACKGROUND,
    BORDER,
    MONO_FONT,
    MUTED_TEXT,
    SANS_FONT,
    SEVERITY_COLOURS,
    SURFACE,
    TEXT,
)

__all__ = [
    "EMPTY_STATE_MESSAGE",
    "FIGURE_HEIGHT",
    "LANE_AXIS_RANGE",
    "LANE_CATEGORIES",
    "MARKER_STYLES",
    "MarkerStyle",
    "STITCH_FRACTIONS",
    "STITCH_SYMBOL",
    "SUTURE_CAPTION",
    "SUTURE_COLOUR",
    "SUTURE_LABEL_FONT_SIZE",
    "SUTURE_LEGEND_NAME",
    "SUTURE_WIDTH",
    "X_AXIS_TITLE",
    "X_PADDING",
    "Y_AXIS_TITLE",
    "build_autopsy_figure",
    "lane_index",
    "render_autopsy_timeline",
    "suture_label",
]

LANE_CATEGORIES: tuple[str, ...] = tuple(lane.value for lane in reversed(LANE_ORDER))
"""Y-axis category order ``("heartbeat", "network", "process")``.

Plotly draws the last category at the top, so the lanes read process, network,
heartbeat from top to bottom.
"""

X_AXIS_TITLE = "Event time (UTC)"
Y_AXIS_TITLE = "Signal source (lane)"
SUTURE_CAPTION = "Sutures show correlated evidence, not proven causation."
EMPTY_STATE_MESSAGE = "Press Step, Reveal all or Auto-play to reveal events."
SUTURE_LEGEND_NAME = "Suture (correlated, not proven)"
SUTURE_COLOUR = SEVERITY_COLOURS["healthy"]
SUTURE_WIDTH = 3
SUTURE_LABEL_FONT_SIZE = 15
FIGURE_HEIGHT = 460
X_PADDING = timedelta(seconds=2)
"""Padding added before the first and after the last scenario timestamp on the x-axis."""

STITCH_SYMBOL = "x-thin"
STITCH_FRACTIONS: tuple[float, ...] = (0.2, 0.4, 0.6, 0.8)
"""Positions of the Stitch_Markers along each suture, as fractions of its length."""
STITCH_SIZE = 8
STITCH_LINE_WIDTH = 1.5
LANE_AXIS_RANGE: tuple[float, float] = (-0.5, len(LANE_CATEGORIES) - 0.5)
"""Range shared by the categorical lane axis ``y`` and the numeric overlay ``yaxis2``.

On a category axis Plotly places category ``i`` of ``categoryarray`` at ``i``, so
with the same range lane heartbeat sits at 0, network at 1 and process at 2 on
both axes, and the stitch markers on ``yaxis2`` fall on the suture lines on ``y``.
"""


class MarkerStyle(NamedTuple):
    """Legend text, colour and symbol for one alert level."""

    legend: str
    colour: str
    symbol: str


MARKER_STYLES: Mapping[AlertLevel, MarkerStyle] = MappingProxyType(
    {
        "none": MarkerStyle("No alert", SEVERITY_COLOURS["healthy"], "circle"),
        "warning": MarkerStyle("Warning alert", SEVERITY_COLOURS["warning"], "diamond"),
        "critical": MarkerStyle("Critical alert", SEVERITY_COLOURS["critical"], "x"),
    }
)
"""Marker style per ``ReplayFrame.alert_level`` value. Symbol and legend text
distinguish the levels, so colour is never the only signal."""

_LEVEL_TEXT: Mapping[AlertLevel, str] = MappingProxyType(
    {"none": "none", "warning": "warning", "critical": "high or critical"}
)


def suture_label(delta_seconds: float) -> str:
    """Return the suture label ``"Δt +S s"`` with S to one decimal place."""
    return f"Δt +{delta_seconds:.1f} s"


def lane_index(lane: str) -> int:
    """Return the numeric position of ``lane`` on both lane axes (heartbeat 0 … process 2)."""
    return LANE_CATEGORIES.index(lane)


def _plot_time(timestamp: datetime) -> datetime:
    """Return a naive UTC datetime, so Plotly shows UTC wall time without any conversion."""
    return timestamp.astimezone(UTC).replace(tzinfo=None)


def _iso_utc(timestamp: datetime) -> str:
    """Format an aware timestamp as ISO 8601 UTC with a ``Z`` suffix."""
    return timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _first_seen(events: Sequence[NormalizedEvent]) -> dict[str, NormalizedEvent]:
    lookup: dict[str, NormalizedEvent] = {}
    for event in events:
        lookup.setdefault(event.event_id, event)
    return lookup


def _alert_ids_by_event(frame: ReplayFrame) -> dict[str, tuple[str, ...]]:
    """Map each event ID to the sorted IDs of the revealed alerts that reference it."""
    collected: dict[str, set[str]] = {}
    for alert in frame.alerts:
        for event_id in alert.event_ids:
            collected.setdefault(event_id, set()).add(alert.alert_id)
    return {event_id: tuple(sorted(ids)) for event_id, ids in collected.items()}


def _metrics_text(event: NormalizedEvent) -> str:
    if not event.metrics:
        return "none"
    return ", ".join(f"{key}={value}" for key, value in sorted(event.metrics.items()))


def _event_hover(event: NormalizedEvent, level: AlertLevel, alert_ids: Sequence[str]) -> str:
    """Hover text for one event marker. Every interpolated value is HTML-escaped."""
    esc = html.escape
    alerts = ", ".join(alert_ids) if alert_ids else "none"
    return "<br>".join(
        (
            f"<b>{esc(event.event_id)}</b>",
            f"time {esc(_iso_utc(event.timestamp))}",
            f"lane {esc(event.event_type.value)} · source {esc(event.source)}",
            f"host {esc(event.host_id)} · service {esc(event.service_id)}"
            f" · process {esc(event.process_id)}",
            f"metrics {esc(_metrics_text(event))}",
            f"alert level {esc(_LEVEL_TEXT[level])} · alerts {esc(alerts)}",
        )
    )


def _suture_hover(link: CrossLaneLink) -> str:
    esc = html.escape
    return "<br>".join(
        (
            f"<b>Suture</b> · group {esc(link.group_id)}",
            f"{esc(link.earlier_event_id)} ({esc(link.earlier_type.value)})"
            f" → {esc(link.later_event_id)} ({esc(link.later_type.value)})",
            esc(suture_label(link.delta_seconds)),
            "correlated, not proven",
        )
    )


def _lane_anchor(frame: ReplayFrame) -> go.Scatter:
    """Invisible trace with one point per lane, so every lane exists even when empty."""
    anchor_x = _plot_time(frame.time_span[0]) if frame.time_span is not None else None
    return go.Scatter(
        x=[anchor_x] * len(LANE_CATEGORIES),
        y=list(LANE_CATEGORIES),
        mode="markers",
        name="lanes",
        marker={"opacity": 0, "size": 1},
        hoverinfo="skip",
        showlegend=False,
    )


def _marker_trace(
    level: AlertLevel,
    events: Sequence[NormalizedEvent],
    alert_ids: Mapping[str, tuple[str, ...]],
) -> go.Scatter:
    style = MARKER_STYLES[level]
    return go.Scatter(
        x=[_plot_time(event.timestamp) for event in events],
        y=[event.event_type.value for event in events],
        mode="markers",
        name=style.legend,
        legendgroup=f"alert-{level}",
        marker={
            "color": style.colour,
            "symbol": style.symbol,
            "size": 13,
            "line": {"color": BACKGROUND, "width": 1.5},
        },
        hovertext=[
            _event_hover(event, level, alert_ids.get(event.event_id, ())) for event in events
        ],
        hovertemplate="%{hovertext}<extra></extra>",
    )


def _stitch_trace(
    link: CrossLaneLink, x0: datetime, x1: datetime, lane0: str, lane1: str
) -> go.Scatter:
    """Four thin-cross Stitch_Markers along one suture, on the numeric overlay axis ``y2``."""
    y0, y1 = lane_index(lane0), lane_index(lane1)
    return go.Scatter(
        x=[x0 + (x1 - x0) * fraction for fraction in STITCH_FRACTIONS],
        y=[y0 + (y1 - y0) * fraction for fraction in STITCH_FRACTIONS],
        yaxis="y2",
        mode="markers",
        name="stitch",
        showlegend=False,
        hoverinfo="skip",
        marker={
            "symbol": STITCH_SYMBOL,
            "size": STITCH_SIZE,
            "color": SUTURE_COLOUR,
            "line": {"width": STITCH_LINE_WIDTH, "color": SUTURE_COLOUR},
        },
        meta={"group_id": link.group_id, "role": "stitch"},
    )


def _add_sutures(figure: go.Figure, frame: ReplayFrame) -> None:
    """Draw one dashed line, its Stitch_Markers and a midpoint ``Δt`` label per suture."""
    lookup = _first_seen(frame.events)
    drawn = 0
    for link in frame.sutures:
        earlier = lookup.get(link.earlier_event_id)
        later = lookup.get(link.later_event_id)
        if earlier is None or later is None:
            # ReplayFrame only holds links whose two events are revealed; skip defensively.
            continue
        x0, x1 = _plot_time(earlier.timestamp), _plot_time(later.timestamp)
        lane0, lane1 = link.earlier_type.value, link.later_type.value
        hover = _suture_hover(link)
        figure.add_trace(
            go.Scatter(
                x=[x0, x1],
                y=[lane0, lane1],
                mode="lines",
                name=SUTURE_LEGEND_NAME,
                legendgroup="sutures",
                showlegend=drawn == 0,
                line={"dash": "dash", "width": SUTURE_WIDTH, "color": SUTURE_COLOUR},
                hovertext=[hover, hover],
                hovertemplate="%{hovertext}<extra></extra>",
                meta={"group_id": link.group_id},
            )
        )
        figure.add_trace(_stitch_trace(link, x0, x1, lane0, lane1))
        figure.add_annotation(
            x=x0 + (x1 - x0) / 2,
            # Category axes place annotations by category index (heartbeat=0, network=1, ...).
            y=(lane_index(lane0) + lane_index(lane1)) / 2,
            text=suture_label(link.delta_seconds),
            hovertext=hover,
            showarrow=False,
            font={"family": MONO_FONT, "color": TEXT, "size": SUTURE_LABEL_FONT_SIZE},
            bgcolor=BACKGROUND,
            bordercolor=SUTURE_COLOUR,
            borderwidth=1,
            borderpad=3,
        )
        drawn += 1


def build_autopsy_figure(frame: ReplayFrame) -> go.Figure:
    """Return the Autopsy timeline figure for ``frame``. Calls no Streamlit API.

    - Three categorical lanes, process on top, then network, then heartbeat. An
      invisible anchor trace keeps every lane present when it has no events.
    - One marker trace per alert level, always in the order no alert, warning,
      critical: green circles, amber diamonds and red crosses, with legend text.
      Hover shows the event ID, UTC timestamp, source, host, service and process
      IDs, measurements and alert IDs.
    - One 3-pixel dashed green suture per link in ``frame.sutures``, from the
      earlier event's marker to the later one, with a ``Δt +S s`` label (monospace,
      size 15) at the midpoint and the ``group_id`` on hover. No other links are drawn.
    - Per suture, one legend-less trace of four ``x-thin`` Stitch_Markers at 20%,
      40%, 60% and 80% of its length, on the invisible numeric overlay axis
      ``yaxis2`` whose lane positions match the categorical lane axis.
    - The x-axis is event time in UTC, fixed to the Scenario_Time_Span with
      2 seconds of padding at each end. The figure is 460 pixels tall.
    """
    alert_ids = _alert_ids_by_event(frame)
    by_level: dict[AlertLevel, list[NormalizedEvent]] = {level: [] for level in MARKER_STYLES}
    for event in frame.events:
        by_level[frame.alert_level(event.event_id)].append(event)

    figure = go.Figure()
    figure.add_trace(_lane_anchor(frame))
    for level, events in by_level.items():
        figure.add_trace(_marker_trace(level, events, alert_ids))
    _add_sutures(figure, frame)

    axis_common = {
        "showline": True,
        "linecolor": TEXT,
        "linewidth": 2,
        "gridcolor": BORDER,
        "zeroline": False,
        "tickfont": {"family": MONO_FONT, "color": TEXT},
    }
    title_font = {"family": SANS_FONT, "color": MUTED_TEXT}
    xaxis: dict[str, object] = {
        **axis_common,
        "type": "date",
        "title": {"text": X_AXIS_TITLE, "font": title_font},
    }
    x_range = _x_range(frame)
    if x_range is not None:
        # Fixed to the whole scenario, so the axis keeps its range while the cursor moves.
        xaxis["range"] = x_range
    figure.update_layout(
        template="plotly_dark",
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        height=FIGURE_HEIGHT,
        margin={"l": 10, "r": 10, "t": 48, "b": 10},
        font={"family": SANS_FONT, "color": TEXT, "size": 13},
        hovermode="closest",
        hoverlabel={
            "bgcolor": BACKGROUND,
            "bordercolor": TEXT,
            "font": {"family": MONO_FONT, "color": TEXT, "size": 12},
            "align": "left",
        },
        legend={
            "orientation": "h",
            "x": 0,
            "xanchor": "left",
            "y": 1.02,
            "yanchor": "bottom",
            "bgcolor": SURFACE,
            "font": {"family": SANS_FONT, "color": TEXT},
        },
        xaxis=xaxis,
        yaxis={
            **axis_common,
            "title": {"text": Y_AXIS_TITLE, "font": title_font},
            "type": "category",
            "categoryorder": "array",
            "categoryarray": list(LANE_CATEGORIES),
            "range": list(LANE_AXIS_RANGE),
            "fixedrange": True,
        },
        yaxis2={
            "type": "linear",
            "overlaying": "y",
            "range": list(LANE_AXIS_RANGE),
            "visible": False,
            "fixedrange": True,
            "showgrid": False,
            "zeroline": False,
        },
    )
    return figure


def _x_range(frame: ReplayFrame) -> list[datetime] | None:
    """Scenario_Time_Span with ``X_PADDING`` at each end, or ``None`` for an empty scenario."""
    if frame.time_span is None:
        return None
    start, end = frame.time_span
    return [_plot_time(start) - X_PADDING, _plot_time(end) + X_PADDING]


def render_autopsy_timeline(frame: ReplayFrame) -> None:
    """Render the Autopsy timeline panel for ``frame``.

    Shows the figure and the caption "Sutures show correlated evidence, not proven
    causation.", or an empty-state message when no event is revealed.
    """
    with st.container(key="sg_panel_timeline"):
        st.markdown('<div class="sg-panel-title">Autopsy timeline</div>', unsafe_allow_html=True)
        if not frame.events:
            st.info(EMPTY_STATE_MESSAGE)
            return
        st.plotly_chart(
            build_autopsy_figure(frame),
            use_container_width=True,
            theme=None,
            key="sg_autopsy_chart",
            config={"displaylogo": False},
        )
        st.caption(SUTURE_CAPTION)
