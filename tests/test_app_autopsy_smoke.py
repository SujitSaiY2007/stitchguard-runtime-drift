"""Streamlit AppTest smoke test of the Autopsy command center on each scenario.

The audit store is pointed at ``":memory:"`` through ``STITCHGUARD_DB_PATH``
before the app runs, and the Streamlit caches are cleared around each test, so
the cached storage resource is opened for the in-memory location and no
``data/*.sqlite3`` file is created or touched.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from config import (
    DATA_DIR,
    DB_PATH_ENV_VAR,
    DEFAULT_SCENARIO,
    IN_MEMORY_DB,
    SCENARIO_FILES,
    resolve_db_path,
)
from core.incident_builder import contains_forbidden_wording

# Run after every other test; see tests/conftest.py for why.
pytestmark = pytest.mark.apptest

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
SCENARIO_KEY = "sg_scenario"
CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
CORRELATED_NOTE = "CORRELATED, NOT PROVEN"
ISOLATED_TITLE = "ISOLATED SIGNAL, NOT ESCALATED"
NO_INCIDENT_TITLE = "No correlated incident"
CURSOR_KEY = "sg_cursor"
AUTOPSY_RATIOS = (1, 2, 1.3)

DbSnapshot = tuple[bool, dict[str, tuple[int, int]]]


def _db_snapshot() -> DbSnapshot:
    """Return whether ``data/`` exists and the size and mtime of every SQLite file in it."""
    if not DATA_DIR.exists():
        return False, {}
    files = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in DATA_DIR.glob("*.sqlite3*")
    }
    return True, files


def _clear_streamlit_caches() -> None:
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture
def in_memory_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[DbSnapshot]:
    """Point the audit store at ``":memory:"`` and yield the ``data/`` snapshot taken first."""
    monkeypatch.setenv(DB_PATH_ENV_VAR, IN_MEMORY_DB)
    assert resolve_db_path() == IN_MEMORY_DB
    before = _db_snapshot()
    _clear_streamlit_caches()
    yield before
    _clear_streamlit_caches()


def _run_scenario(scenario: str) -> AppTest:
    at = AppTest.from_file(str(APP_PATH), default_timeout=60)
    at.run()
    assert not at.exception, [exception.value for exception in at.exception]
    at.selectbox(key=SCENARIO_KEY).select(scenario).run()
    assert not at.exception, [exception.value for exception in at.exception]
    assert at.selectbox(key=SCENARIO_KEY).value == scenario
    return at


def _page_text(at: AppTest) -> str:
    parts = [element.value for element in at.markdown]
    parts.extend(element.value for element in at.caption)
    return "\n".join(str(part) for part in parts)


@pytest.mark.parametrize("scenario", list(SCENARIO_FILES))
def test_each_scenario_renders_its_evidence_card_without_error(
    in_memory_db: DbSnapshot, scenario: str
) -> None:
    """Validates: Requirements 8.14, 10.1, 10.2, 10.3, 10.4, 10.5, 13.6."""
    at = _run_scenario(scenario)
    text = _page_text(at)

    assert "SIMULATION ONLY" in text
    assert not contains_forbidden_wording(text)

    if scenario == "Cascading Failure":
        assert CASCADE_INCIDENT_ID in text
        assert CORRELATED_NOTE in text
        assert at.selectbox(key="sg_incident").value == CASCADE_INCIDENT_ID
    elif scenario == "Isolated Anomaly":
        assert ISOLATED_TITLE in text
        assert "INC-" not in text
        assert CORRELATED_NOTE not in text
    else:
        assert NO_INCIDENT_TITLE in text
        assert "INC-" not in text

    assert _db_snapshot() == in_memory_db, "the smoke test must not create or touch data/*.sqlite3"


def _expander_labels(at: AppTest) -> list[str]:
    return [str(expander.label) for expander in at.expander]


def _button_labels(at: AppTest) -> list[str]:
    return [str(button.label) for button in at.button]


def test_first_run_selects_the_cascade_fully_revealed(in_memory_db: DbSnapshot) -> None:
    """Validates: Requirements 8.12, 8.15, 10.1, 11.2, 13.15."""
    at = AppTest.from_file(str(APP_PATH), default_timeout=60)
    at.run()
    assert not at.exception, [exception.value for exception in at.exception]

    assert at.selectbox(key=SCENARIO_KEY).value == DEFAULT_SCENARIO == "Cascading Failure"
    assert at.session_state[CURSOR_KEY] == 20
    text = _page_text(at)
    assert "event 20 of 20" in text
    assert CASCADE_INCIDENT_ID in text
    assert "Alerts (40)" in _expander_labels(at)
    assert "Approve & simulate" in _button_labels(at)

    weights = [column.weight for column in at.columns]
    total = sum(AUTOPSY_RATIOS)
    expected = [ratio / total for ratio in AUTOPSY_RATIOS]
    assert any(
        weights[index : index + 3] == pytest.approx(expected) for index in range(len(weights))
    ), weights
    assert _db_snapshot() == in_memory_db


def test_reset_then_step_to_cursor_7_shows_the_high_incident(in_memory_db: DbSnapshot) -> None:
    """Validates: Requirements 14.5, 14.9, 10.1, 13.15."""
    at = AppTest.from_file(str(APP_PATH), default_timeout=60)
    at.run()
    at.button(key="sg_reset").click().run()
    assert not at.exception, [exception.value for exception in at.exception]
    assert at.session_state[CURSOR_KEY] == 0
    for _ in range(7):
        at.button(key="sg_step").click().run()
        assert not at.exception, [exception.value for exception in at.exception]

    assert at.session_state[CURSOR_KEY] == 7
    text = _page_text(at)
    assert "event 7 of 20" in text
    assert CASCADE_INCIDENT_ID in text
    assert '<span class="sg-badge sg-badge-high">HIGH</span>' in text
    assert '<span class="sg-badge sg-badge-critical">CRITICAL</span>' not in text
    assert "Alerts (14)" in _expander_labels(at)
    # KPI row comes from the same prefix frame: 7 events and 14 alerts revealed.
    metrics = {str(metric.label): str(metric.value) for metric in at.metric}
    assert metrics["EVENTS RECEIVED"] == "7"
    assert metrics["ACTIVE ALERTS"] == "14"
    assert metrics["INCIDENTS"] == "1"
    assert _db_snapshot() == in_memory_db
