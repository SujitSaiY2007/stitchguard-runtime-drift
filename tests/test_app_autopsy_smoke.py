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

from config import DATA_DIR, DB_PATH_ENV_VAR, IN_MEMORY_DB, SCENARIO_FILES, resolve_db_path
from core.incident_builder import contains_forbidden_wording

# Run after every other test; see tests/conftest.py for why.
pytestmark = pytest.mark.apptest

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
SCENARIO_KEY = "sg_scenario"
CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
CORRELATED_NOTE = "CORRELATED, NOT PROVEN"
ISOLATED_TITLE = "ISOLATED SIGNAL, NOT ESCALATED"
NO_INCIDENT_TITLE = "No correlated incident"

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
