"""Configurable runtime drift detection.

Rules are selected by event type and metric name only. Thresholds, units and
rationales come from ``BaselineRule`` records, never from this module.
"""

import math
import sys

from config import DEFAULT_BASELINE_RULES, BaselineRule
from core.event_schema import DriftAlert, NormalizedEvent, Severity

__all__ = ["BaselineRule", "DEFAULT_BASELINE_RULES", "detect_drift"]


def _deviation_score(value: float, baseline: float, critical: float) -> float:
    """Return ``max(0, (value - baseline) / (critical - baseline))``.

    All arguments are in the rule's unit; the result is a unitless ratio.
    When ``critical == baseline`` the ratio is undefined, so return ``0.0`` for
    ``value <= baseline`` and ``1.0`` otherwise to keep the score finite.
    """
    denominator = critical - baseline
    if denominator == 0:
        return 0.0 if value <= baseline else 1.0
    ratio = (value - baseline) / denominator
    if math.isinf(ratio):  # overflow from a denormal denominator; clamp to stay finite
        return sys.float_info.max if ratio > 0 else 0.0
    return max(0.0, ratio)


def detect_drift(
    event: NormalizedEvent,
    rules: tuple[BaselineRule, ...] = DEFAULT_BASELINE_RULES,
) -> list[DriftAlert]:
    """Evaluate one event against baseline rules and return drift alerts.

    Rules match on ``event.event_type`` and ``rule.metric_name`` only. A rule
    whose metric is absent from ``event.metrics`` is skipped. Comparisons are
    inclusive: ``value >= warning`` raises a warning and ``value >= critical``
    raises a critical alert. Metric values and thresholds share the rule's unit.
    ``created_at`` is the event timestamp (UTC), so output is deterministic.

    Args:
        event: Normalized event to evaluate.
        rules: Baseline rules to apply.

    Returns:
        Alerts sorted by ``rule_id``; empty when nothing crosses a threshold.

    Raises:
        ValueError: A matching metric is a ``bool``, ``str`` or other
            non-``int``/``float`` value. The message names the rule ID, the
            metric name and the event ID.
    """
    alerts: list[DriftAlert] = []
    event_type = event.event_type.value
    for rule in rules:
        if rule.event_type != event_type or rule.metric_name not in event.metrics:
            continue
        raw = event.metrics[rule.metric_name]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(
                f"Rule {rule.rule_id}: metric {rule.metric_name!r} on event "
                f"{event.event_id!r} must be an int or float, got {type(raw).__name__}"
            )
        value = float(raw)
        if value >= rule.critical_threshold:
            severity, level, threshold = Severity.CRITICAL, "critical", rule.critical_threshold
        elif value >= rule.warning_threshold:
            severity, level, threshold = Severity.WARNING, "warning", rule.warning_threshold
        else:
            continue
        alerts.append(
            DriftAlert(
                alert_id=f"{rule.rule_id}:{event.event_id}",
                rule_id=rule.rule_id,
                title=rule.rule_id,
                description=(
                    f"{rule.metric_name} reached {value} {rule.unit}, at or above the "
                    f"{level} threshold of {float(threshold)} {rule.unit} "
                    f"(baseline {float(rule.baseline_value)} {rule.unit}, rule {rule.rule_id})"
                ),
                severity=severity,
                source_type=event.event_type,
                observed_value=value,
                baseline_value=float(rule.baseline_value),
                deviation_score=_deviation_score(
                    value, float(rule.baseline_value), float(rule.critical_threshold)
                ),
                event_ids=[event.event_id],
                created_at=event.timestamp,
                host_id=event.host_id,
                service_id=event.service_id,
                process_id=event.process_id,
            )
        )
    return sorted(alerts, key=lambda alert: alert.rule_id)
