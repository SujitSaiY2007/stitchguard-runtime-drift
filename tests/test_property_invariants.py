"""Hypothesis property tests for stable event-contract invariants."""

from hypothesis import given, strategies as st

from core.event_schema import CorrelatedIncident, NormalizedEvent, Severity


def make_event_payload(event_id: str) -> dict[str, object]:
    """Build a valid event payload with a supplied stable identifier."""
    return {
        "event_id": event_id,
        "event_type": "process",
        "source": "property-test",
        "timestamp": "2026-12-01T10:00:00Z",
        "host_id": "host-property",
        "service_id": "service-property",
        "process_id": "process-property",
        "metrics": {},
        "attributes": {},
    }


@given(
    st.text(
        alphabet=st.characters(
            whitelist_categories=("Lu", "Ll", "Nd"),
            whitelist_characters="-_.",
        ),
        min_size=1,
        max_size=48,
    )
)
def test_valid_event_identifiers_survive_contract_validation(event_id: str) -> None:
    """Realistic alphanumeric identifiers remain stable through validation."""
    event = NormalizedEvent.model_validate(make_event_payload(event_id))
    assert event.event_id == event_id


def test_identifier_trims_ordinary_leading_and_trailing_spaces() -> None:
    """Human-entered identifiers are normalized for ordinary surrounding spaces."""
    event = NormalizedEvent.model_validate(make_event_payload("  event-safe-1  "))
    assert event.event_id == "event-safe-1"


@given(st.integers(min_value=1, max_value=300))
def test_incident_accepts_only_configured_window_range(window_seconds: int) -> None:
    """A generated valid window is retained by the validated incident contract."""
    incident = CorrelatedIncident.model_validate(
        {
            "incident_id": "property-incident",
            "title": "Generated correlation window",
            "severity": Severity.WARNING,
            "start_time": "2026-12-01T10:00:00Z",
            "end_time": "2026-12-01T10:00:30Z",
            "host_id": "host-property",
            "service_id": "service-property",
            "process_id": "process-property",
            "evidence_event_ids": ["evidence-a", "evidence-b"],
            "correlation_window_seconds": window_seconds,
            "explanation": "Generated window accepted by the contract.",
        }
    )
    assert incident.correlation_window_seconds == window_seconds
    assert 1 <= incident.correlation_window_seconds <= 300
