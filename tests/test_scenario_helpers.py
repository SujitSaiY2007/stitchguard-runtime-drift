"""Checks that the fixture loader yields the documented event counts."""

import pytest

from tests.scenario_helpers import SCENARIO_COUNTS, load_scenario


@pytest.mark.parametrize(("name", "expected"), list(SCENARIO_COUNTS.items()))
def test_load_scenario_returns_documented_count(name: str, expected: int) -> None:
    assert len(load_scenario(name)) == expected
