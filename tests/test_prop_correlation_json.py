"""Property test for the JSON round trip of ``CorrelationReport``."""

from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st

from core.correlation_engine import CorrelationReport, correlate_events
from tests.strategies_drift import event_sets, invalid_metric_values, normalized_events, numeric_values


@st.composite
def _events_with_duplicates(draw):
    base = list(
        draw(event_sets(metric_values=st.one_of(numeric_values, invalid_metric_values))).values()
    )
    extras = []
    if base:
        for _ in range(draw(st.integers(min_value=0, max_value=3))):
            target = draw(st.sampled_from(base))
            extras.append(
                draw(
                    normalized_events(
                        event_id=target.event_id,
                        metric_values=st.one_of(numeric_values, invalid_metric_values),
                    )
                )
            )
    return draw(st.permutations(base + extras))


# Feature: drift-and-correlation-engine, Property 33
# **Validates: Requirements 5.16**
@settings(max_examples=50)
@given(events=_events_with_duplicates())
def test_report_json_round_trip(events) -> None:
    report = correlate_events(events)
    dump = report.model_dump(mode="json")
    text = json.dumps(dump)
    assert CorrelationReport.model_validate(dump) == report
    assert CorrelationReport.model_validate(json.loads(text)) == report
