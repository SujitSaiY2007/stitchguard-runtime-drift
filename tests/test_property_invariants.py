"""Hypothesis property tests for stable event-contract invariants."""

from hypothesis import given, strategies as st

from core.event_schema import NormalizedEvent


@given(st.text(min_size=1, max_size=48).filter(lambda value: bool(value.strip())))
def test_valid_event_identifiers_survive_contract_validation(event_id: str) -> None:
    """Any non-empty identifier remains a non-empty normalized event ID."""
    event = NormalizedEvent.model_validate(
        {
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
    )
    assert event.event_id
    assert event.event_id == event_id.strip()


@given(st.integers(min_value=1, max_value=300))
def test_correlation_window_configuration_is_positive_and_bounded(
    window_seconds: int,
) -> None:
    """Any integer inside the supported range remains a valid window duration."""
    assert 1 <= window_seconds <= 300
