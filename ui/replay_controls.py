"""Deterministic replay controls: Step, Reveal all, Reset and the Auto-play toggle.

Every cursor change goes through ``next_cursor``, the Step_Function. Auto-play is
a UI-layer timer: an ``st.fragment(run_every=AUTOPLAY_INTERVAL_SECONDS)`` ticker
that calls the same ``"step"`` command a user can press, then reruns the whole
page. The timer decides only when a step happens, never what a step reveals, so
the frames shown during Auto-play equal the frames shown by pressing Step
repeatedly. ``core/``, ``adapters/`` and ``database/`` stay timer-free.

Session-state contract (keys from the design):

- ``sg_loaded_scenario``: the scenario the state below belongs to.
- ``sg_cursor``: number of revealed events.
- ``sg_autoplay``: the Auto-play toggle's widget key.
- ``sg_autoplay_stop``: a request to turn Auto-play off on the next full run.
  A widget key cannot be written after the widget renders in the same run, so
  the ticker sets this flag and ``ensure_state`` applies it before the toggle
  renders.
- ``sg_page_run`` / ``sg_ticker_seen_run``: the full-run counter (incremented by
  ``mark_full_run`` at the top of every full run in ``app.py``) and the value
  the ticker last saw. Streamlit also calls a fragment once during every full
  run; the ticker skips that call so each step waits for the timer.
- ``sg_simulated_actions``, ``sg_action_status``, ``sg_last_simulation``:
  playbook state, cleared on scenario change and on Reset. The simulated
  actions are the Session_Simulations in simulation order; the current
  Simulated_Environment is never stored but derived from them and the frame's
  initial environment (``ui.playbook_panel.current_environment``).
"""

from __future__ import annotations

import html
from collections.abc import Callable, MutableMapping
from datetime import UTC, datetime
from typing import Any, Literal, get_args

import streamlit as st

from core.pipeline import PipelineResult, ReplayFrame

__all__ = [
    "ACTION_STATUS_KEY",
    "AUTOPLAY_INTERVAL_SECONDS",
    "AUTOPLAY_KEY",
    "AUTOPLAY_STOP_KEY",
    "CURSOR_KEY",
    "LAST_SIMULATION_KEY",
    "LOADED_SCENARIO_KEY",
    "PAGE_RUN_KEY",
    "REPLAY_COMMANDS",
    "ReplayCommand",
    "SIMULATED_ACTIONS_KEY",
    "TICKER_SEEN_RUN_KEY",
    "apply_command",
    "autoplay_tick",
    "clear_playbook_state",
    "ensure_state",
    "format_utc",
    "mark_full_run",
    "next_cursor",
    "position_text",
    "render_replay_controls",
    "ticker_step",
]

ReplayCommand = Literal["step", "reveal_all", "reset"]
REPLAY_COMMANDS: tuple[str, ...] = get_args(ReplayCommand)
AUTOPLAY_INTERVAL_SECONDS = 0.6

LOADED_SCENARIO_KEY = "sg_loaded_scenario"
CURSOR_KEY = "sg_cursor"
AUTOPLAY_KEY = "sg_autoplay"
AUTOPLAY_STOP_KEY = "sg_autoplay_stop"
PAGE_RUN_KEY = "sg_page_run"
TICKER_SEEN_RUN_KEY = "sg_ticker_seen_run"
SIMULATED_ACTIONS_KEY = "sg_simulated_actions"
ACTION_STATUS_KEY = "sg_action_status"
LAST_SIMULATION_KEY = "sg_last_simulation"

_STOPS_AUTOPLAY = frozenset({"reveal_all", "reset"})

SessionState = MutableMapping[str, Any]


# --------------------------------------------------------------------------- pure functions


def next_cursor(command: ReplayCommand, cursor: int, total: int) -> int:
    """Return the cursor after ``command``. This is the Step_Function.

    ``step`` reveals one more event, ``reveal_all`` reveals every event and
    ``reset`` reveals none. The input cursor is clamped to ``0..total`` first,
    so the result is always in that range.

    Raises:
        ValueError: ``total`` is negative or ``command`` is unknown.
    """
    if total < 0:
        raise ValueError(f"total must be >= 0, got {total}")
    current = max(0, min(cursor, total))
    if command == "step":
        return min(current + 1, total)
    if command == "reveal_all":
        return total
    if command == "reset":
        return 0
    raise ValueError(f"unknown replay command {command!r}; valid: {', '.join(REPLAY_COMMANDS)}")


def autoplay_tick(cursor: int, total: int) -> tuple[int, bool]:
    """Advance Auto-play by one step.

    Returns ``(next_cursor("step", cursor, total), keep_running)``. ``keep_running``
    is False once the new cursor equals ``total``, and on every later call.
    """
    advanced = next_cursor("step", cursor, total)
    return advanced, advanced < total


def format_utc(value: datetime) -> str:
    """Format an aware datetime as ``YYYY-MM-DD HH:MM:SS UTC``."""
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _replay_time_text(replay_time: datetime | None) -> str:
    return format_utc(replay_time) if replay_time is not None else "no events revealed"


def position_text(cursor: int, total: int, replay_time: datetime | None) -> str:
    """Return ``"event N of M · replay time ..."`` for the replay position line."""
    return f"event {cursor} of {total} · replay time {_replay_time_text(replay_time)}"


# --------------------------------------------------------------------------- session state


def _state(state: SessionState | None) -> SessionState:
    return st.session_state if state is None else state


def _settle_autoplay(state: SessionState, total: int) -> None:
    """Apply a pending stop request, and keep Auto-play off once every event is revealed.

    Must run before the Auto-play toggle renders in the current run.
    """
    if state.pop(AUTOPLAY_STOP_KEY, False):
        state[AUTOPLAY_KEY] = False
    if state.get(AUTOPLAY_KEY) and state.get(CURSOR_KEY, 0) >= total:
        state[AUTOPLAY_KEY] = False


def mark_full_run(state: SessionState | None = None) -> int:
    """Increment ``sg_page_run``. Call at the top of every full run in ``app.py``.

    A fragment-only rerun does not execute this, which is how the Auto-play
    ticker tells its in-run call apart from a timer rerun.
    """
    state = _state(state)
    counter = int(state.get(PAGE_RUN_KEY, 0)) + 1
    state[PAGE_RUN_KEY] = counter
    return counter


def clear_playbook_state(state: SessionState) -> None:
    """Clear the Session_Simulations, the session action statuses and the last simulation.

    Afterwards the derived Simulated_Environment equals the frame's initial
    environment. The audit store is not touched.
    """
    state[SIMULATED_ACTIONS_KEY] = ()
    state[ACTION_STATUS_KEY] = {}
    state[LAST_SIMULATION_KEY] = None


def ensure_state(
    scenario: str, result: PipelineResult, state: SessionState | None = None
) -> None:
    """Initialise or reset replay and playbook state for ``scenario``.

    On a scenario change (including the first run) the cursor reveals every
    event, Auto-play is off, and the Session_Simulations, action statuses and
    last simulation are cleared. On every run the
    cursor is clamped to ``0..len(result.events)`` and a pending
    ``sg_autoplay_stop`` request is applied. Call before the toggle renders.
    """
    state = _state(state)
    total = len(result.events)
    if state.get(LOADED_SCENARIO_KEY) != scenario:
        state[LOADED_SCENARIO_KEY] = scenario
        state[CURSOR_KEY] = next_cursor("reveal_all", 0, total)
        state[AUTOPLAY_KEY] = False
        state.pop(AUTOPLAY_STOP_KEY, None)
        clear_playbook_state(state)
    else:
        state[CURSOR_KEY] = max(0, min(int(state.get(CURSOR_KEY, total)), total))
        if AUTOPLAY_KEY not in state:
            state[AUTOPLAY_KEY] = False
    _settle_autoplay(state, total)


def apply_command(state: SessionState, command: ReplayCommand, total: int) -> int:
    """Move the cursor with ``command`` through the Step_Function and return it.

    Reveal all and Reset also turn Auto-play off. Reset also clears the
    Session_Simulations, the action statuses and the last simulation; Step and
    Reveal all leave them unchanged. Used by the button callbacks, which
    Streamlit runs before the script body, so writing the toggle's key is
    allowed there.
    """
    cursor = next_cursor(command, int(state.get(CURSOR_KEY, 0)), total)
    state[CURSOR_KEY] = cursor
    if command in _STOPS_AUTOPLAY:
        state[AUTOPLAY_KEY] = False
    if command == "reset":
        clear_playbook_state(state)
    return cursor


def ticker_step(state: SessionState, total: int) -> bool:
    """Run one Auto-play ticker call and return True when the page should rerun.

    The in-run call that Streamlit makes during every full run is detected by
    ``sg_page_run`` differing from ``sg_ticker_seen_run``: it records the counter
    and does not step. A timer rerun sees equal values and steps once through
    ``autoplay_tick``. On reaching the end it sets ``sg_autoplay_stop``, because
    the toggle has already rendered and its key cannot be written in this run.
    Nothing happens when Auto-play is off or the full-run counter is missing.
    """
    if PAGE_RUN_KEY not in state:
        return False
    page_run = state[PAGE_RUN_KEY]
    if state.get(TICKER_SEEN_RUN_KEY) != page_run:
        state[TICKER_SEEN_RUN_KEY] = page_run
        return False
    if not state.get(AUTOPLAY_KEY):
        return False
    cursor, keep_running = autoplay_tick(int(state.get(CURSOR_KEY, 0)), total)
    state[CURSOR_KEY] = cursor
    if not keep_running:
        state[AUTOPLAY_STOP_KEY] = True
    return True


# --------------------------------------------------------------------------- Streamlit wiring


def _on_command(command: ReplayCommand, total: int) -> None:
    apply_command(st.session_state, command, total)


def _autoplay_ticker(total: int) -> None:
    """Fragment body: step on timer reruns, then rerun the whole page."""
    if ticker_step(st.session_state, total):
        st.rerun()  # scope="app": KPI, stream, timeline and evidence refresh


def render_replay_controls(
    result: PipelineResult, frame_for: Callable[[int], ReplayFrame] | None = None
) -> ReplayFrame:
    """Render the replay controls and return the Replay_Frame for the current cursor.

    Requires ``ensure_state`` (and ``mark_full_run``) earlier in the same run.
    Step, Reveal all and Auto-play are disabled when every event is revealed;
    Reset is disabled when none is.

    Args:
        result: The full-scenario analysis.
        frame_for: Returns the Replay_Frame for a clamped cursor. Defaults to
            ``result.frame``; ``app.py`` passes a cached lookup.
    """
    state = st.session_state
    total = len(result.events)
    _settle_autoplay(state, total)
    cursor = max(0, min(int(state.get(CURSOR_KEY, total)), total))
    at_end = cursor >= total
    at_start = cursor <= 0
    frame = (frame_for or result.frame)(cursor)

    with st.container(key="sg_replay_controls"):
        step_col, reveal_col, reset_col, play_col, position_col = st.columns(
            [1, 1.2, 1, 1.3, 4], vertical_alignment="center"
        )
        step_col.button(
            "Step",
            key="sg_step",
            icon=":material/skip_next:",
            help="Reveal the next event in file order.",
            on_click=_on_command,
            args=("step", total),
            disabled=at_end,
        )
        reveal_col.button(
            "Reveal all",
            key="sg_reveal_all",
            icon=":material/fast_forward:",
            help="Reveal every remaining event. Turns Auto-play off.",
            on_click=_on_command,
            args=("reveal_all", total),
            disabled=at_end,
        )
        reset_col.button(
            "Reset",
            key="sg_reset",
            icon=":material/restart_alt:",
            help="Hide every event. Turns Auto-play off.",
            on_click=_on_command,
            args=("reset", total),
            disabled=at_start,
        )
        play_col.toggle(
            "Auto-play",
            key=AUTOPLAY_KEY,
            help=(
                f"Steps one event about every {AUTOPLAY_INTERVAL_SECONDS} s until every "
                "event is revealed. Shows the same frames as pressing Step."
            ),
            disabled=at_end,
        )
        position = html.escape(position_text(cursor, total, frame.replay_time))
        position_col.markdown(
            f'<div class="sg-replay-position">{position}</div>', unsafe_allow_html=True
        )

    if state.get(AUTOPLAY_KEY) and not at_end:
        st.fragment(run_every=AUTOPLAY_INTERVAL_SECONDS)(_autoplay_ticker)(total)
    return frame
