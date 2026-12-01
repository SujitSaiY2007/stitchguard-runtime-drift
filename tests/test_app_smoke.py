"""Boot and fixture-loading smoke tests for the Streamlit foundation shell."""

from app import load_scenario, workspace_readiness
from config import SCENARIO_FILES


def test_all_scenarios_load_through_the_application_reader() -> None:
    """The bootable app reader validates every committed JSONL fixture."""
    expected_counts = {
        "Normal Runtime": 15,
        "Cascading Failure": 20,
        "Isolated Anomaly": 15,
    }

    for scenario_name, expected_count in expected_counts.items():
        records, errors = load_scenario(SCENARIO_FILES[scenario_name])
        assert errors == []
        assert len(records) == expected_count


def test_all_required_kiro_artifacts_are_reported_present() -> None:
    """The app readiness panel finds every committed steering/spec/hook artifact."""
    readiness = workspace_readiness()
    assert readiness
    assert all(present for _, present in readiness)
