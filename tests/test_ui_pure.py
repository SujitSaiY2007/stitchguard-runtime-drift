"""Pure UI logic: the Step_Function, Auto-play ticks and the Autopsy timeline figure.

No Streamlit script runs here. The replay helpers take a plain dict as session
state, and ``build_autopsy_figure`` returns a Plotly figure without calling
Streamlit.
"""

from __future__ import annotations

from datetime import UTC
from typing import Any

import plotly.graph_objects as go
import pytest

from config import SCENARIO_FILES
from core.event_schema import Severity
from core.pipeline import PipelineResult, ReplayFrame, run_scenario
from ui.dashboard import default_scenario_index
from ui.incident_timeline import (
    LANE_CATEGORIES,
    MARKER_STYLES,
    build_autopsy_figure,
    suture_label,
)
from ui.replay_controls import (
    AUTOPLAY_KEY,
    AUTOPLAY_STOP_KEY,
    CURSOR_KEY,
    apply_command,
    autoplay_tick,
    ensure_state,
    mark_full_run,
    next_cursor,
    ticker_step,
)

CASCADE = "Cascading Failure"
ISOLATED = "Isolated Anomaly"
NORMAL = "Normal Runtime"


@pytest.fixture(scope="module")
def results() -> dict[str, PipelineResult]:
    return {name: run_scenario(path) for name, path in SCENARIO_FILES.items()}


# --- Step_Function -----------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "cursor", "total", "expected"),
    [
        ("step", 0, 20, 1),
        ("step", 19, 20, 20),
        ("step", 20, 20, 20),
        ("step", 0, 0, 0),
        ("reveal_all", 0, 20, 20),
        ("reveal_all", 7, 20, 20),
        ("reset", 20, 20, 0),
        ("reset", 0, 20, 0),
        # Out-of-range cursors are clamped to 0..total before the command applies.
        ("step", -5, 20, 1),
        ("step", 99, 20, 20),
        ("reset", 99, 20, 0),
        ("reveal_all", -1, 3, 3),
    ],
)
def test_next_cursor_applies_each_command_within_bounds(
    command: Any, cursor: int, total: int, expected: int
) -> None:
    """Validates: Requirements 8.3."""
    assert next_cursor(command, cursor, total) == expected


def test_next_cursor_rejects_unknown_command_and_negative_total() -> None:
    """Validates: Requirements 8.3."""
    with pytest.raises(ValueError, match="unknown replay command 'play'"):
        next_cursor("play", 0, 5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="total must be >= 0"):
        next_cursor("step", 0, -1)


# --- Auto-play ---------------------------------------------------------------


@pytest.mark.parametrize(("start", "total"), [(0, 1), (0, 5), (3, 5), (0, 20), (13, 20)])
def test_autoplay_ticks_equal_repeated_steps_and_stop_exactly_at_the_end(
    start: int, total: int
) -> None:
    """Validates: Requirements 8.6, 8.7, 13.10."""
    stepped: list[int] = []
    cursor = start
    while cursor < total:
        cursor = next_cursor("step", cursor, total)
        stepped.append(cursor)

    ticked: list[int] = []
    keeps: list[bool] = []
    cursor, keep = start, True
    while keep:
        cursor, keep = autoplay_tick(cursor, total)
        ticked.append(cursor)
        keeps.append(keep)

    assert ticked == stepped
    assert keeps == [True] * (len(stepped) - 1) + [False]
    # Every later call stays at the end and keeps reporting the stop.
    assert autoplay_tick(total, total) == (total, False)
    assert autoplay_tick(total + 3, total) == (total, False)


def _autoplay_cursors(result: PipelineResult, start: int) -> tuple[list[int], dict[str, Any]]:
    """Drive the Auto-play session-state plumbing the way the Streamlit runs do.

    Each full run counts itself, syncs state and (while Auto-play is on and the
    end is not reached) renders the ticker fragment. Streamlit calls the fragment
    once in the full run, which must not step, then on the timer rerun, which
    steps once and asks for a full-page rerun.
    """
    state: dict[str, Any] = {}
    total = len(result.events)
    mark_full_run(state)
    ensure_state(CASCADE, result, state)
    state[CURSOR_KEY] = start
    state[AUTOPLAY_KEY] = True

    cursors: list[int] = []
    for _ in range(total + 2):
        mark_full_run(state)
        ensure_state(CASCADE, result, state)
        if not state[AUTOPLAY_KEY] or state[CURSOR_KEY] >= total:
            break
        assert ticker_step(state, total) is False, "the in-run fragment call must not step"
        assert ticker_step(state, total) is True, "the timer rerun must step and rerun"
        cursors.append(state[CURSOR_KEY])
    return cursors, state


@pytest.mark.parametrize("start", [0, 6, 19])
def test_autoplay_session_frames_equal_repeated_step_frames(
    results: dict[str, PipelineResult], start: int
) -> None:
    """Validates: Requirements 8.6, 8.7, 13.10."""
    result = results[CASCADE]
    total = len(result.events)

    cursors, state = _autoplay_cursors(result, start)

    step_state: dict[str, Any] = {CURSOR_KEY: start}
    stepped: list[int] = []
    while step_state[CURSOR_KEY] < total:
        stepped.append(apply_command(step_state, "step", total))

    assert cursors == stepped
    assert [result.frame(c) for c in cursors] == [result.frame(c) for c in stepped]
    assert state[CURSOR_KEY] == total
    assert state[AUTOPLAY_KEY] is False
    assert AUTOPLAY_STOP_KEY not in state


@pytest.mark.parametrize("command", ["reveal_all", "reset"])
def test_reveal_all_and_reset_turn_autoplay_off(command: Any) -> None:
    """Validates: Requirements 8.8."""
    state: dict[str, Any] = {CURSOR_KEY: 4, AUTOPLAY_KEY: True}
    cursor = apply_command(state, command, 20)
    assert cursor == next_cursor(command, 4, 20)
    assert state[AUTOPLAY_KEY] is False

    state = {CURSOR_KEY: 4, AUTOPLAY_KEY: True}
    assert apply_command(state, "step", 20) == 5
    assert state[AUTOPLAY_KEY] is True


# --- Autopsy timeline figure ---------------------------------------------------


def _sutures(figure: go.Figure) -> list[go.Scatter]:
    return [trace for trace in figure.data if trace.mode == "lines"]


def _labels(figure: go.Figure) -> list[str]:
    return [annotation.text for annotation in figure.layout.annotations]


def _plot_time(frame: ReplayFrame, event_id: str) -> object:
    (event,) = [event for event in frame.events if event.event_id == event_id]
    return event.timestamp.astimezone(UTC).replace(tzinfo=None)


def _assert_three_lanes(figure: go.Figure) -> None:
    assert tuple(figure.layout.yaxis.categoryarray) == ("heartbeat", "network", "process")
    assert tuple(figure.layout.yaxis.categoryarray) == LANE_CATEGORIES
    anchor = figure.data[0]
    assert anchor.showlegend is False
    assert tuple(anchor.y) == LANE_CATEGORIES


def test_cascade_full_frame_has_two_labelled_dashed_sutures(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 9.1, 9.2, 9.3, 9.4, 13.10."""
    frame = results[CASCADE].frame(20)
    figure = build_autopsy_figure(frame)

    _assert_three_lanes(figure)
    legend = [
        trace.name
        for trace in figure.data
        if trace.mode == "markers" and trace.showlegend is not False
    ]
    assert legend == ["No alert", "Warning alert", "Critical alert"]
    assert [MARKER_STYLES[level].symbol for level in ("none", "warning", "critical")] == [
        "circle",
        "diamond",
        "x",
    ]
    assert figure.layout.xaxis.title.text == "Event time (UTC)"
    assert figure.layout.yaxis.title.text == "Signal source (lane)"

    sutures = _sutures(figure)
    assert len(sutures) == 2
    assert all(trace.line.dash == "dash" for trace in sutures)
    assert _labels(figure) == ["Δt +5.0 s", "Δt +4.0 s"]
    assert [suture_label(link.delta_seconds) for link in frame.sutures] == _labels(figure)

    first, second = sutures
    assert tuple(first.y) == ("process", "network")
    assert tuple(first.x) == (
        _plot_time(frame, "cascade-proc-06"),
        _plot_time(frame, "cascade-net-01"),
    )
    assert tuple(second.y) == ("network", "heartbeat")
    assert tuple(second.x) == (
        _plot_time(frame, "cascade-net-07"),
        _plot_time(frame, "cascade-hb-01"),
    )
    group_id = results[CASCADE].incidents[0].correlation.group_id
    assert [trace.meta["group_id"] for trace in sutures] == [group_id, group_id]


def test_cascade_frame_at_cursor_7_has_one_suture_and_a_high_incident(
    results: dict[str, PipelineResult],
) -> None:
    """Validates: Requirements 9.3, 13.10, 14.9."""
    frame = results[CASCADE].frame(7)
    figure = build_autopsy_figure(frame)

    (record,) = frame.incidents
    assert record.incident.incident_id == "INC-cascade-proc-01-20261201T100000Z"
    assert record.incident.severity == Severity.HIGH
    (link,) = frame.sutures
    assert link.group_id == record.correlation.group_id
    _assert_three_lanes(figure)
    (suture,) = _sutures(figure)
    assert suture.line.dash == "dash"
    assert tuple(suture.y) == ("process", "network")
    assert _labels(figure) == ["Δt +5.0 s"]


def test_isolated_frame_has_no_sutures(results: dict[str, PipelineResult]) -> None:
    """Validates: Requirements 9.4."""
    result = results[ISOLATED]
    figure = build_autopsy_figure(result.frame(len(result.events)))

    _assert_three_lanes(figure)
    assert _sutures(figure) == []
    assert _labels(figure) == []


@pytest.mark.parametrize("cursor", [0, 6])
def test_three_lanes_are_present_even_when_empty(
    results: dict[str, PipelineResult], cursor: int
) -> None:
    """Validates: Requirements 9.1."""
    frame = results[CASCADE].frame(cursor)
    figure = build_autopsy_figure(frame)

    _assert_three_lanes(figure)
    drawn_lanes = {
        lane for trace in figure.data[1:] if trace.mode == "markers" for lane in trace.y
    }
    assert drawn_lanes == ({"process"} if cursor else set())
    assert _sutures(figure) == []


@pytest.mark.parametrize("scenario", [NORMAL, CASCADE, ISOLATED])
def test_figure_draws_exactly_the_frame_sutures_at_every_cursor(
    results: dict[str, PipelineResult], scenario: str
) -> None:
    """Validates: Requirements 9.3, 9.4."""
    result = results[scenario]
    for cursor in range(len(result.events) + 1):
        frame = result.frame(cursor)
        sutures = _sutures(build_autopsy_figure(frame))
        assert [trace.meta["group_id"] for trace in sutures] == [
            link.group_id for link in frame.sutures
        ]


@pytest.mark.parametrize(
    ("default", "expected"),
    [("Cascading Failure", 1), ("Isolated Anomaly", 2), (None, 0), ("Missing Scenario", 0)],
)
def test_default_scenario_index_selects_the_listed_default_else_the_first(
    default: str | None, expected: int
) -> None:
    """Validates: Requirements 8.15."""
    assert default_scenario_index(list(SCENARIO_FILES), default) == expected
