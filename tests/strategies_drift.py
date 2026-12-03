"""Shared bounded Hypothesis strategies for the drift-and-correlation-engine properties.

Conventions for every property test that uses these strategies:

* Decorate each property with ``@settings(max_examples=50)``.
* Put a ``# Feature: drift-and-correlation-engine, Property N`` comment directly
  above the test, where ``N`` is the property number in the design document.
* Do not sleep, read the wall clock, or suppress failing examples (no
  ``assume``-based filtering of counterexamples, no ``HealthCheck`` suppression,
  no ``derandomize`` tricks that hide failures).

All numeric and temporal ranges are explicit and bounded, and all timestamps are
derived from a fixed reference instant, so generation is deterministic in shape.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import strategies as st

from config import DEFAULT_BASELINE_RULES, BaselineRule
from core.event_schema import DriftAlert, EventType, NormalizedEvent, Severity

# Fixed reference instant: never read from the wall clock.
BASE_TIME = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
MAX_OFFSET_SECONDS = 600
MAX_EVENTS = 12
MAX_RULES = 4

METRIC_MIN = -1_000_000.0
METRIC_MAX = 1_000_000.0

EVENT_TYPE_VALUES = tuple(member.value for member in EventType)
DEFAULT_METRIC_NAMES = tuple(sorted({rule.metric_name for rule in DEFAULT_BASELINE_RULES}))

_ID_ALPHABET = st.characters(min_codepoint=97, max_codepoint=122)

hosts = st.sampled_from(["host-a", "host-b", "host-c"])
services = st.sampled_from(["svc-1", "svc-2", "svc-3"])
processes = st.sampled_from(["proc-1", "proc-2", "proc-3"])
sources = st.sampled_from(["src-process", "src-network", "src-heartbeat"])
event_types = st.sampled_from(list(EventType))
severities = st.sampled_from(list(Severity))

finite_floats = st.floats(
    min_value=METRIC_MIN, max_value=METRIC_MAX, allow_nan=False, allow_infinity=False
)
small_ints = st.integers(min_value=-1_000_000, max_value=1_000_000)
numeric_values = st.one_of(small_ints, finite_floats)
# Values the detector must reject for a rule-relevant metric.
invalid_metric_values = st.one_of(
    st.booleans(),
    st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=8),
)

_NAIVE_MIN = BASE_TIME.replace(tzinfo=None)
_NAIVE_MAX = (BASE_TIME + timedelta(seconds=MAX_OFFSET_SECONDS)).replace(tzinfo=None)
timestamps = st.datetimes(
    min_value=_NAIVE_MIN,
    max_value=_NAIVE_MAX,
    timezones=st.just(timezone.utc),
)


@st.composite
def baseline_rules(
    draw: st.DrawFn,
    event_type: str | None = None,
    metric_name: str | None = None,
    rule_id: str | None = None,
) -> BaselineRule:
    """Draw a valid rule with baseline <= warning <= critical."""
    baseline = draw(st.floats(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False))
    warn_gap = draw(st.floats(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False))
    crit_gap = draw(st.floats(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False))
    warning = baseline + warn_gap
    critical = warning + crit_gap
    return BaselineRule(
        rule_id=rule_id or "BL-" + draw(st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=6)),
        event_type=event_type or draw(st.sampled_from(EVENT_TYPE_VALUES)),
        metric_name=metric_name or draw(st.sampled_from(DEFAULT_METRIC_NAMES)),
        unit="unit",
        baseline_value=baseline,
        warning_threshold=warning,
        critical_threshold=critical,
        rationale="Generated rule for property tests.",
    )


@st.composite
def invalid_baseline_args(draw: st.DrawFn) -> dict[str, object]:
    """Draw constructor kwargs that violate the threshold ordering."""
    baseline = draw(st.floats(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False))
    gap = draw(st.floats(min_value=0.001, max_value=1000, allow_nan=False, allow_infinity=False))
    warn_below_baseline = draw(st.booleans())
    if warn_below_baseline:
        warning, critical = baseline - gap, baseline + gap
    else:
        warning, critical = baseline + gap, baseline
    return {
        "rule_id": "BL-" + draw(st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=6)),
        "event_type": draw(st.sampled_from(EVENT_TYPE_VALUES)),
        "metric_name": draw(st.sampled_from(DEFAULT_METRIC_NAMES)),
        "unit": "unit",
        "baseline_value": baseline,
        "warning_threshold": warning,
        "critical_threshold": critical,
        "rationale": "Invalid ordering.",
    }


@st.composite
def rule_tuples(draw: st.DrawFn) -> tuple[BaselineRule, ...]:
    """Draw 1..MAX_RULES rules with unique rule IDs."""
    rules = draw(
        st.lists(baseline_rules(), min_size=1, max_size=MAX_RULES, unique_by=lambda r: r.rule_id)
    )
    return tuple(rules)


@st.composite
def normalized_events(
    draw: st.DrawFn,
    event_id: str | None = None,
    metric_values: st.SearchStrategy[object] | None = None,
    metric_names: tuple[str, ...] = DEFAULT_METRIC_NAMES,
) -> NormalizedEvent:
    """Draw an event with bounded timestamp, entity fields and metrics.

    ``metric_values`` defaults to int/float values; pass ``invalid_metric_values``
    or ``st.one_of(numeric_values, invalid_metric_values)`` to include ``bool``
    and ``str`` values for rule-relevant metrics.
    """
    values = metric_values if metric_values is not None else numeric_values
    names = draw(st.lists(st.sampled_from(metric_names), max_size=3, unique=True))
    metrics = {name: draw(values) for name in names}
    return NormalizedEvent(
        event_id=event_id or "evt-" + str(draw(st.integers(min_value=0, max_value=10_000))),
        event_type=draw(event_types),
        source=draw(sources),
        timestamp=draw(timestamps),
        host_id=draw(hosts),
        service_id=draw(services),
        process_id=draw(processes),
        metrics=metrics,
        attributes={},
    )


@st.composite
def mixed_value_events(draw: st.DrawFn) -> NormalizedEvent:
    """Draw an event whose metrics may be int, float, bool or str."""
    return draw(
        normalized_events(metric_values=st.one_of(numeric_values, invalid_metric_values))
    )


@st.composite
def event_sets(
    draw: st.DrawFn,
    max_size: int = MAX_EVENTS,
    metric_values: st.SearchStrategy[object] | None = None,
) -> dict[str, NormalizedEvent]:
    """Draw a mapping of unique event ID to event, in arbitrary insertion order."""
    count = draw(st.integers(min_value=0, max_value=max_size))
    events: dict[str, NormalizedEvent] = {}
    for index in range(count):
        event_id = f"evt-{index}"
        events[event_id] = draw(normalized_events(event_id=event_id, metric_values=metric_values))
    keys = draw(st.permutations(list(events)))
    return {key: events[key] for key in keys}


@st.composite
def drift_alerts(draw: st.DrawFn) -> DriftAlert:
    """Draw a valid ``DriftAlert`` with bounded fields and unique event IDs."""
    event_ids = draw(
        st.lists(
            st.integers(min_value=0, max_value=MAX_EVENTS).map(lambda n: f"evt-{n}"),
            min_size=1,
            max_size=3,
            unique=True,
        )
    )
    rule_id = "BL-" + draw(st.text(alphabet=_ID_ALPHABET, min_size=1, max_size=6))
    return DriftAlert(
        alert_id=f"{rule_id}:{event_ids[0]}",
        rule_id=rule_id,
        title=rule_id,
        description="Generated alert.",
        severity=draw(st.sampled_from([Severity.WARNING, Severity.CRITICAL])),
        source_type=draw(event_types),
        observed_value=draw(finite_floats),
        baseline_value=draw(finite_floats),
        deviation_score=draw(st.floats(min_value=0, max_value=1000, allow_nan=False)),
        event_ids=event_ids,
        created_at=draw(timestamps),
        host_id=draw(hosts),
        service_id=draw(services),
        process_id=draw(processes),
    )
