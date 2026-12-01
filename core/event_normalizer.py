"""Source-payload normalization boundary."""

from collections.abc import Mapping

from core.event_schema import NormalizedEvent


def normalize_event(payload: Mapping[str, object]) -> NormalizedEvent:
    """Validate a raw adapter payload into the canonical event contract.

    Implement mapping rules and source-specific diagnostics under SPEC-02/03.
    """
    raise NotImplementedError("Implement payload normalization under SPEC-02 and SPEC-03.")
