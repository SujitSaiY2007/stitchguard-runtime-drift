"""Cascading failure scenario: one CRITICAL correlated group across three sources."""

from datetime import timedelta

from core.correlation_engine import correlate_events
from core.event_schema import Severity
from tests.scenario_helpers import load_scenario


def test_cascading_failure_yields_single_critical_group() -> None:
    """Validates: Requirements 4.9, 7.3."""
    events = load_scenario("cascading_failure")
    report = correlate_events(events)

    critical = [r for r in report.results if r.severity == Severity.CRITICAL]
    assert len(critical) == 1
    group = critical[0]

    # `sources` holds collector names; map member events back to their event types.
    by_id = {e.event_id: e for e in events}
    member_types = {by_id[i].event_type.value for i in group.event_ids}
    assert {"process", "network", "heartbeat"} <= member_types
    assert len(group.sources) >= 3
    assert group.window_end - group.window_start <= timedelta(seconds=60)

    rule_ids = set(group.rule_ids)
    assert any(r.startswith("BL-PROC-") for r in rule_ids)
    assert any(r.startswith("BL-NET-") for r in rule_ids)
    assert any(r.startswith("BL-HB-") for r in rule_ids)
