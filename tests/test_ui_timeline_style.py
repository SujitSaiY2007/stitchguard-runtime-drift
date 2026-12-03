"""Autopsy timeline styling: height, fixed x range, suture style and Stitch_Markers.

``build_autopsy_figure`` calls no Streamlit API, so these tests inspect the Plotly
figure directly. The stitch markers sit on the numeric overlay axis ``yaxis2``;
the checks below confirm that its lane positions match the categorical lane axis,
so the markers fall on the suture lines.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import plotly.graph_objects as go
import pytest

from config import SCENARIO_FILES
from core.pipeline import PipelineResult, ReplayFrame, run_scenario
from ui.incident_timeline import (
    FIGURE_HEIGHT,
    LANE_CATEGORIES,
    MARKER_STYLES,
    STITCH_FRACTIONS,
    build_autopsy_figure,
    lane_index,
)

CASCADE = "Cascading Failure"
GREEN = "#00FF66"


@pytest.fixture(scope="module")
def cascade() -> PipelineResult:
    return run_scenario(Path(SCENARIO_FILES[CASCADE]))


def _sutures(figure: go.Figure) -> list[go.Scatter]:
    return [trace for trace in figure.data if trace.mode == "lines"]


def _stitches(figure: go.Figure) -> list[go.Scatter]:
    return [
        trace
        for trace in figure.data
        if isinstance(trace.meta, dict) and trace.meta.get("role") == "stitch"
    ]


def _naive_utc(timestamp: datetime) -> datetime:
    return timestamp.astimezone(UTC).replace(tzinfo=None)


def _as_datetime(value: object) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def test_figure_height_is_460(cascade: PipelineResult) -> None:
    """Validates: Requirements 9.8, 13.15."""
    assert FIGURE_HEIGHT == 460
    assert build_autopsy_figure(cascade.frame(20)).layout.height == 460


def test_x_range_is_the_padded_scenario_span_at_every_cursor(cascade: PipelineResult) -> None:
    """Validates: Requirements 9.8, 13.15."""
    start = min(event.timestamp for event in cascade.events)
    end = max(event.timestamp for event in cascade.events)
    expected = (
        _naive_utc(start) - timedelta(seconds=2),
        _naive_utc(end) + timedelta(seconds=2),
    )
    ranges = []
    for cursor in (1, 7, 20):
        figure = build_autopsy_figure(cascade.frame(cursor))
        ranges.append(tuple(_as_datetime(value) for value in figure.layout.xaxis.range))
        # The invisible lane anchor sits at the scenario start, not at a revealed event.
        assert {_as_datetime(x) for x in figure.data[0].x} == {_naive_utc(start)}
    assert ranges == [expected, expected, expected]


def test_sutures_are_three_pixel_dashed_green_lines(cascade: PipelineResult) -> None:
    """Validates: Requirements 9.3, 9.9, 13.15."""
    sutures = _sutures(build_autopsy_figure(cascade.frame(20)))
    assert len(sutures) == 2
    for trace in sutures:
        assert trace.line.dash == "dash"
        assert trace.line.width == 3
        assert trace.line.color == GREEN


def test_each_suture_has_four_x_thin_stitches_on_its_line(cascade: PipelineResult) -> None:
    """Validates: Requirements 9.9, 13.15."""
    figure = build_autopsy_figure(cascade.frame(20))
    sutures = _sutures(figure)
    stitches = _stitches(figure)
    assert len(stitches) == len(sutures) == 2

    # Overlay axis shares the lane axis range, so numeric index i is category i.
    assert figure.layout.yaxis2.overlaying == "y"
    assert figure.layout.yaxis2.visible is False
    assert tuple(figure.layout.yaxis2.range) == tuple(figure.layout.yaxis.range) == (-0.5, 2.5)
    assert [lane_index(lane) for lane in LANE_CATEGORIES] == [0, 1, 2]
    assert LANE_CATEGORIES == ("heartbeat", "network", "process")

    for suture, stitch in zip(sutures, stitches, strict=True):
        assert stitch.meta == {"group_id": suture.meta["group_id"], "role": "stitch"}
        assert stitch.yaxis == "y2"
        assert stitch.showlegend is False
        assert stitch.hoverinfo == "skip"
        assert stitch.marker.symbol == "x-thin"
        assert stitch.marker.size == 8
        assert stitch.marker.line.width == 1.5
        assert stitch.marker.line.color == GREEN
        assert len(stitch.x) == len(stitch.y) == 4

        y0, y1 = (lane_index(lane) for lane in suture.y)
        x0, x1 = (_as_datetime(x) for x in suture.x)
        low, high = sorted((y0, y1))
        for fraction, x, y in zip(STITCH_FRACTIONS, stitch.x, stitch.y, strict=True):
            # Strictly between the endpoint lanes, and on the straight suture line.
            assert low < y < high
            assert y == pytest.approx(y0 + (y1 - y0) * fraction)
            assert _as_datetime(x) == x0 + (x1 - x0) * fraction
        assert STITCH_FRACTIONS == (0.2, 0.4, 0.6, 0.8)


def test_stitch_symbol_differs_from_critical_and_labels_are_size_15(
    cascade: PipelineResult,
) -> None:
    """Validates: Requirements 9.9, 9.10, 13.15."""
    figure = build_autopsy_figure(cascade.frame(20))
    critical = [trace for trace in figure.data if trace.name == "Critical alert"]
    assert len(critical) == 1
    assert critical[0].marker.symbol == "x" == MARKER_STYLES["critical"].symbol
    assert {trace.marker.symbol for trace in _stitches(figure)} == {"x-thin"}

    annotations = figure.layout.annotations
    assert [annotation.text for annotation in annotations] == ["Δt +5.0 s", "Δt +4.0 s"]
    assert all(annotation.font.size == 15 for annotation in annotations)


@pytest.mark.parametrize(("cursor", "expected"), [(6, 0), (7, 1), (14, 2)])
def test_stitch_traces_follow_the_frame_sutures(
    cascade: PipelineResult, cursor: int, expected: int
) -> None:
    """Validates: Requirements 9.3, 9.9."""
    frame: ReplayFrame = cascade.frame(cursor)
    figure = build_autopsy_figure(frame)
    stitches = _stitches(figure)
    assert len(stitches) == len(frame.sutures) == expected
    legend_names = {trace.name for trace in figure.data if trace.showlegend is not False}
    assert "stitch" not in legend_names
