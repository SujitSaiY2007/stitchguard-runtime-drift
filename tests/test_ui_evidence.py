"""Evidence panel helpers: Incident_Offset text, the probable sequence and the alert count.

These tests use the pure helpers of ``ui/evidence_panel.py`` on real replay
frames of ``cascading_failure.jsonl``. No Streamlit script runs here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from config import SCENARIO_FILES
from core.event_schema import EventType, Severity
from core.incident_builder import IncidentRecord, SequenceStep
from core.pipeline import PipelineResult, run_scenario
from ui.evidence_panel import (
    alerts_expander_label,
    incident_offset_text,
    incident_summary_html,
    select_record,
)

CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"


@pytest.fixture(scope="module")
def cascade() -> PipelineResult:
    return run_scenario(SCENARIO_FILES["Cascading Failure"])


def _selected(cascade: PipelineResult, cursor: int) -> IncidentRecord:
    record = select_record(cascade.frame(cursor).incidents, None)
    assert record is not None
    assert record.incident.incident_id == CASCADE_INCIDENT_ID
    return record


def test_offsets_of_the_full_cascade_are_measured_from_the_incident_start(
    cascade: PipelineResult,
) -> None:
    """Validates: Requirements 10.6, 10.7."""
    record = _selected(cascade, 20)
    start = record.incident.start_time

    assert [incident_offset_text(step, start) for step in record.sequence] == [
        "T+0 s",
        "T+17 s",
        "T+34 s",
    ]
    # SequenceStep keeps the offset from the previous step.
    assert [step.offset_seconds for step in record.sequence] == [0.0, 17.0, 17.0]


def test_offset_keeps_one_decimal_for_fractional_seconds() -> None:
    """Validates: Requirements 10.6."""
    start = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    step = SequenceStep(
        event_type=EventType.NETWORK,
        first_event_id="net-1",
        first_seen=start + timedelta(seconds=4.5),
        offset_seconds=4.5,
    )

    assert incident_offset_text(step, start) == "T+4.5 s"


def test_summary_of_the_full_cascade_shows_the_three_offsets(cascade: PipelineResult) -> None:
    """Validates: Requirements 10.6, 13.15."""
    markup = incident_summary_html(_selected(cascade, 20))

    for text in ("T+0 s", "T+17 s", "T+34 s"):
        assert text in markup
    # The previous-step suffix is gone.
    assert "+17.0 s" not in markup


@pytest.mark.parametrize(
    ("cursor", "severity", "count"),
    [(7, Severity.HIGH, 14), (14, Severity.CRITICAL, 28), (20, Severity.CRITICAL, 40)],
)
def test_alert_expander_counts_the_alerts_of_the_prefix_record(
    cascade: PipelineResult, cursor: int, severity: Severity, count: int
) -> None:
    """Validates: Requirements 10.1, 13.15."""
    record = _selected(cascade, cursor)

    assert record.incident.severity is severity
    assert len(record.alerts) == count
    assert alerts_expander_label(record) == f"Alerts ({count})"
