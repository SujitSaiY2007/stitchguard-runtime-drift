"""Property tests for correlation result severity and explainability."""

from __future__ import annotations

from datetime import timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from core.correlation_engine import correlate_events
from core.event_schema import DriftAlert, EventType, NormalizedEvent, Severity
from tests.strategies_drift import BASE_TIME, hosts, services, sources


@st.composite
def _single_group_inputs(draw: st.DrawFn):
    """Draw events sharing host and service (one group) with one alert each."""
    host = draw(hosts)
    service = draw(services)
    count = draw(st.integers(min_value=1, max_value=8))
    event_sources = draw(st.lists(sources, min_size=count, max_size=count))
    alert_severities = draw(
        st.lists(
            st.sampled_from([Severity.WARNING, Severity.CRITICAL]),
            min_size=count,
            max_size=count,
        )
    )
    events: list[NormalizedEvent] = []
    alerts: list[DriftAlert] = []
    for index, (source, severity) in enumerate(zip(event_sources, alert_severities)):
        event_id = f"evt-{index}"
        timestamp = BASE_TIME + timedelta(seconds=index)
        events.append(
            NormalizedEvent(
                event_id=event_id,
                event_type=EventType.PROCESS,
                source=source,
                timestamp=timestamp,
                host_id=host,
                service_id=service,
                process_id="proc-1",
                metrics={},
                attributes={},
            )
        )
        alerts.append(
            DriftAlert(
                alert_id=f"BL-x:{event_id}",
                rule_id="BL-x",
                title="BL-x",
                description="Generated alert.",
                severity=severity,
                source_type=EventType.PROCESS,
                observed_value=1.0,
                baseline_value=0.0,
                deviation_score=1.0,
                event_ids=[event_id],
                created_at=timestamp,
                host_id=host,
                service_id=service,
                process_id="proc-1",
            )
        )
    return events, alerts


# Feature: drift-and-correlation-engine, Property 25
@settings(max_examples=50)
@given(data=_single_group_inputs())
def test_severity_ladder_by_distinct_source_count(data) -> None:
    """**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5**"""
    events, alerts = data
    report = correlate_events(events, alerts)

    assert len(report.results) == 1
    result = report.results[0]
    distinct = {event.source for event in events}
    has_critical = any(alert.severity == Severity.CRITICAL for alert in alerts)

    assert result.severity in {Severity.WARNING, Severity.HIGH, Severity.CRITICAL}
    assert set(result.sources) == distinct
    if len(distinct) == 1:
        expected = Severity.WARNING
    elif len(distinct) == 2:
        expected = Severity.CRITICAL if has_critical else Severity.HIGH
    else:
        expected = Severity.CRITICAL
    assert result.severity == expected


# Feature: drift-and-correlation-engine, Property 30
@settings(max_examples=50)
@given(data=_single_group_inputs())
def test_explanation_wording_constraint(data) -> None:
    """**Validates: Requirements 5.7, 5.8**"""
    import re

    events, alerts = data
    report = correlate_events(events, alerts)

    assert report.results
    for result in report.results:
        assert result.explanations
        for sentence in result.explanations:
            lowered = sentence.lower()
            assert "correlated" in lowered or "probable" in lowered
            assert re.search(r"\bcaus(?:e|ed)\b", lowered) is None
