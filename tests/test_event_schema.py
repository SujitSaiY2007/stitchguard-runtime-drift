"""Unit tests for the strict Pydantic v2 domain contracts."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from core.event_schema import (
    ActionStatus,
    ActionType,
    ContainmentAction,
    CorrelatedIncident,
    EventType,
    NormalizedEvent,
    Severity,
)


def event_payload(**overrides: object) -> dict[str, object]:
    """Return one valid normalized event payload for tests."""
    payload: dict[str, object] = {
        "event_id": "test-event-001",
        "event_type": "process",
        "source": "test-process-collector",
        "timestamp": "2026-12-01T10:00:00Z",
        "host_id": "host-test-01",
        "service_id": "service-test-01",
        "process_id": "process-test-01",
        "metrics": {"spawn_count": 1, "cpu_pct": 12.5},
        "attributes": {"fixture": "unit-test"},
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize("event_type", list(EventType))
def test_supported_event_types_validate(event_type: EventType) -> None:
    """All supported telemetry source types share the same event contract."""
    event = NormalizedEvent.model_validate(event_payload(event_type=event_type.value))
    assert event.event_type == event_type
    assert event.host_id == "host-test-01"


def test_timestamp_is_utc_aware() -> None:
    """Z-designated timestamps are accepted and normalized to UTC."""
    event = NormalizedEvent.model_validate(event_payload())
    assert event.timestamp.tzinfo == timezone.utc
    assert event.timestamp.utcoffset() is not None


@pytest.mark.parametrize(
    "timestamp",
    ["2026-12-01T10:00:00", "2026-12-01T15:30:00+05:30"],
)
def test_naive_and_non_utc_timestamps_are_rejected(timestamp: str) -> None:
    """The normalized event boundary rejects timestamps without a UTC offset."""
    with pytest.raises(ValidationError):
        NormalizedEvent.model_validate(event_payload(timestamp=timestamp))


@pytest.mark.parametrize("missing_key", ["host_id", "service_id", "process_id"])
def test_mandatory_linking_keys_cannot_be_omitted(missing_key: str) -> None:
    """Every event must carry all three explicit entity relationship keys."""
    payload = event_payload()
    payload.pop(missing_key)
    with pytest.raises(ValidationError):
        NormalizedEvent.model_validate(payload)


def test_unknown_top_level_fields_are_rejected() -> None:
    """The domain schema rejects unreviewed top-level payload changes."""
    with pytest.raises(ValidationError):
        NormalizedEvent.model_validate(event_payload(unreviewed_field="not-allowed"))


def test_non_finite_measurements_are_rejected() -> None:
    """NaN and infinity cannot enter baseline calculations."""
    with pytest.raises(ValidationError):
        NormalizedEvent.model_validate(event_payload(metrics={"cpu_pct": float("nan")}))


def test_incident_requires_valid_time_interval_and_multiple_evidence_ids() -> None:
    """An incident must have ordered UTC boundaries and distinct evidence."""
    payload = {
        "incident_id": "incident-001",
        "title": "Cross-source runtime anomaly",
        "severity": Severity.CRITICAL,
        "start_time": "2026-12-01T10:00:00Z",
        "end_time": "2026-12-01T10:00:20Z",
        "host_id": "host-test-01",
        "service_id": "service-test-01",
        "process_id": "process-test-01",
        "evidence_event_ids": ["event-1", "event-2"],
        "correlation_window_seconds": 60,
        "explanation": "Shared entity keys and event-time window matched.",
    }
    incident = CorrelatedIncident.model_validate(payload)
    assert incident.causal_status == "unproven"
    with pytest.raises(ValidationError):
        CorrelatedIncident.model_validate(
            {**payload, "end_time": "2026-12-01T09:59:59Z"}
        )


def test_simulated_action_requires_execution_time_and_forbids_commands() -> None:
    """Completed simulation records must be auditable and command-free."""
    base = {
        "action_id": "action-001",
        "incident_id": "incident-001",
        "action_type": ActionType.PRESERVE_EVIDENCE,
        "status": ActionStatus.SIMULATED,
        "created_at": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        "requested_by": "operator-demo",
        "rationale": "Preserve the incident evidence in the simulation.",
        "audit_details": {"result": "simulated-only"},
    }
    with pytest.raises(ValidationError):
        ContainmentAction.model_validate(base)
    action = ContainmentAction.model_validate(
        {**base, "executed_at": datetime(2026, 12, 1, 10, 0, 5, tzinfo=timezone.utc)}
    )
    assert action.mode == "simulation"
    with pytest.raises(ValidationError):
        ContainmentAction.model_validate({**base, "command": "never-allowed"})
