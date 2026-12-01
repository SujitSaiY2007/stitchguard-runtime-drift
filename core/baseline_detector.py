"""Configurable runtime drift detection contracts."""

from dataclasses import dataclass

from core.event_schema import DriftAlert, NormalizedEvent


@dataclass(frozen=True)
class BaselineRule:
    """Threshold rule for one event type and numeric metric."""

    rule_id: str
    event_type: str
    metric_name: str
    baseline_value: float
    warning_threshold: float
    critical_threshold: float


def detect_drift(
    event: NormalizedEvent,
    rules: tuple[BaselineRule, ...],
) -> list[DriftAlert]:
    """Evaluate an event against explicit baseline rules.

    Implement deterministic scoring and alert explanation under SPEC-04.
    """
    raise NotImplementedError("Implement baseline drift evaluation under SPEC-04.")
