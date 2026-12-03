"""Shared pytest configuration.

Tests marked ``apptest`` (Streamlit ``AppTest`` runs) are moved to the end of
the run, keeping their relative order. An ``AppTest`` run imports about a
thousand Streamlit, pyarrow and Plotly modules lazily, after collection. When
packages are installed in a location Hypothesis does not recognise as
site-packages (for example the Windows user site), Hypothesis parses every one
of those new modules for constants on the next property test's first draw,
which trips its ``too_slow`` health check. Running the AppTest tests last keeps
every property test's input generation independent of them without
suppressing any health check.
"""

from __future__ import annotations

import pytest

APPTEST_MARKER = "apptest"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", f"{APPTEST_MARKER}: Streamlit AppTest run; scheduled after all other tests"
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    items.sort(key=lambda item: item.get_closest_marker(APPTEST_MARKER) is not None)
