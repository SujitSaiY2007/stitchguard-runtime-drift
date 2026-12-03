"""Source-payload normalization boundary."""

from collections.abc import Mapping

from core.event_schema import NormalizedEvent


def normalize_event(payload: Mapping[str, object]) -> NormalizedEvent:
    """Validate a source mapping against the canonical Pydantic event contract.

    Adapters must provide all relationship keys explicitly. The normalizer
    deliberately does not fabricate host, service, or process identifiers.
    Pydantic validation errors are allowed to propagate to the replay boundary.
    """
    return NormalizedEvent.model_validate(dict(payload))
