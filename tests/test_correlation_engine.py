"""Unit tests for ``core.correlation_engine.correlate_events``."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.baseline_detector import detect_drift
from core.correlation_engine import (
    Conflict,
    CorrelationReport,
    CorrelationResult,
    correlate_events,
)
from core.event_schema import NormalizedEvent, Severity

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

# (event_type, metric, warning value, critical value) per source.
SOURCES = {
    "process": ("process", "cpu_pct", 70, 90),
    "network": ("network", "connection_count", 25, 50),
    "heartbeat": ("heartbeat", "latency_ms", 300, 1500),
}


def make_event(
    event_id: str,
    source: str = "process",
    level: str = "warning",
    seconds: float = 0,
    host: str = "host-1",
    service: str = "svc-1",
    process: str = "proc-1",
    metrics: dict | None = None,
) -> NormalizedEvent:
    event_type, metric, warn, crit = SOURCES[source]
    value = warn if level == "warning" else crit
    return NormalizedEvent(
        event_id=event_id,
        event_type=event_type,
        source=source,
        timestamp=T0 + timedelta(seconds=seconds),
        host_id=host,
        service_id=service,
        process_id=process,
        metrics={metric: value} if metrics is None else metrics,
    )


# ---- severity ladder -------------------------------------------------------


def test_ladder_single_source_is_warning() -> None:
    report = correlate_events([make_event("e1", "process", "critical")])
    assert [r.severity for r in report.results] == [Severity.WARNING]


def test_ladder_two_sources_without_critical_is_high() -> None:
    report = correlate_events(
        [make_event("e1", "process"), make_event("e2", "network", seconds=5)]
    )
    assert len(report.results) == 1
    assert report.results[0].severity == Severity.HIGH
    assert report.results[0].sources == ("network", "process")


def test_ladder_two_sources_with_critical_is_critical() -> None:
    report = correlate_events(
        [make_event("e1", "process", "critical"), make_event("e2", "network", seconds=5)]
    )
    assert report.results[0].severity == Severity.CRITICAL


def test_ladder_three_sources_is_critical() -> None:
    report = correlate_events(
        [
            make_event("e1", "process"),
            make_event("e2", "network", seconds=5),
            make_event("e3", "heartbeat", seconds=10),
        ]
    )
    assert report.results[0].severity == Severity.CRITICAL
    assert len(report.results[0].sources) == 3


# ---- grouping window -------------------------------------------------------


def test_window_span_of_exactly_60_seconds_is_one_group() -> None:
    report = correlate_events(
        [make_event("e1"), make_event("e2", seconds=60)]
    )
    assert len(report.results) == 1


def test_window_span_of_61_seconds_is_two_groups() -> None:
    report = correlate_events(
        [make_event("e1"), make_event("e2", seconds=61)]
    )
    assert len(report.results) == 2


def test_different_hosts_never_group() -> None:
    report = correlate_events(
        [make_event("e1"), make_event("e2", "network", seconds=1, host="host-2")]
    )
    assert len(report.results) == 2


def test_process_map_links_different_services() -> None:
    events = [
        make_event("e1", "process", service="svc-a", process="p-a"),
        make_event("e2", "network", seconds=5, service="svc-b", process="p-b"),
    ]
    assert len(correlate_events(events).results) == 2
    pmap = {("host-1", "p-a"): "entity-x", ("host-1", "p-b"): "entity-x"}
    report = correlate_events(events, process_map=pmap)
    assert len(report.results) == 1
    assert report.results[0].shared_keys_mapping()["process_entity"] == "entity-x"


# ---- duplicates and invalid events -----------------------------------------


def test_conflicting_duplicate_keeps_first_and_lists_conflict() -> None:
    first = make_event("e1", metrics={"cpu_pct": 70})
    second = make_event("e1", metrics={"cpu_pct": 95})
    report = correlate_events([first, second])
    assert len(report.conflicts) == 1
    conflict = report.conflicts[0]
    assert isinstance(conflict, Conflict)
    assert conflict.event_id == "e1"
    assert "metrics" in conflict.differing_fields
    assert conflict.rejected_position == 1
    assert report.results[0].event_ids == ("e1",)
    assert report.results[0].severity == Severity.WARNING
    assert report.results[0].alert_ids == ("BL-PROC-CPU:e1",)


def test_identical_duplicate_is_not_a_conflict() -> None:
    event = make_event("e1")
    report = correlate_events([event, event.model_copy()])
    assert report.conflicts == ()
    assert len(report.results) == 1


@pytest.mark.parametrize("bad", [True, "high"])
def test_invalid_metric_is_reported_and_excluded(bad: object) -> None:
    invalid = make_event("bad", "network", seconds=1, metrics={"connection_count": bad})
    valid_a = make_event("e1", "process")
    valid_b = make_event("e2", "heartbeat", seconds=2)
    report = correlate_events([valid_a, invalid, valid_b])

    assert [i.event_id for i in report.invalid_events] == ["bad"]
    assert report.invalid_events[0].reason
    assert report.conflicts == ()
    assert len(report.results) == 1
    result = report.results[0]
    assert "bad" not in result.event_ids
    assert "bad" not in report.late_events
    assert result.sources == ("heartbeat", "process")
    assert result.severity == Severity.HIGH


def test_only_invalid_input_gives_no_results() -> None:
    invalid = make_event("bad", metrics={"cpu_pct": "x"})
    report = correlate_events([invalid])
    assert report.results == ()
    assert [i.event_id for i in report.invalid_events] == ["bad"]


def test_repeated_invalid_event_is_listed_once() -> None:
    invalid = make_event("bad", metrics={"cpu_pct": True})
    report = correlate_events([invalid, invalid.model_copy()])
    assert len(report.invalid_events) == 1
    assert report.conflicts == ()


# ---- late events, foreign alerts, wording ----------------------------------


def test_late_events_are_grouped_and_listed() -> None:
    report = correlate_events(
        [make_event("old"), make_event("new", "network", seconds=120)]
    )
    assert report.late_events == ("old",)
    grouped = {eid for r in report.results for eid in r.event_ids}
    assert grouped == {"old", "new"}


def test_foreign_alerts_are_ignored() -> None:
    present = make_event("e1")
    foreign = detect_drift(make_event("ghost", "network", "critical", host="host-9"))
    report = correlate_events([present], foreign)
    assert report.results == ()
    assert report.conflicts == ()


def test_explanations_say_correlated_or_probable_never_caused() -> None:
    report = correlate_events(
        [make_event("e1", "process", "critical"), make_event("e2", "network", seconds=3)]
    )
    text = " ".join(report.results[0].explanations).lower()
    assert "correlated" in text or "probable" in text
    assert "caused" not in text


# ---- source scan and schema ------------------------------------------------


def test_modules_and_rule_table_contain_no_scenario_file_name() -> None:
    names = [p.name for p in (ROOT / "scenarios").glob("*.jsonl")]
    assert names
    sources = [
        (ROOT / "core" / name).read_text(encoding="utf-8")
        for name in ("correlation_engine.py", "baseline_detector.py", "event_schema.py")
    ]
    config_text = (ROOT / "config.py").read_text(encoding="utf-8")
    sources.append(config_text[config_text.index("class BaselineRule") :])
    for text in sources:
        for name in names:
            assert name not in text
            assert name.removesuffix(".jsonl") not in text


def test_result_models_are_frozen_with_tuple_collections() -> None:
    report = correlate_events(
        [make_event("e1", "process"), make_event("e2", "network", seconds=3)]
    )
    result = report.results[0]
    with pytest.raises(ValidationError):
        result.severity = Severity.INFO  # type: ignore[misc]
    with pytest.raises(ValidationError):
        report.results = ()  # type: ignore[misc]
    for name in (
        "sources", "event_ids", "alert_ids", "shared_keys",
        "time_deltas", "rule_ids", "explanations",
    ):
        assert isinstance(getattr(result, name), tuple)
    for name in ("results", "late_events", "conflicts", "invalid_events"):
        assert isinstance(getattr(report, name), tuple)
    assert isinstance(report, CorrelationReport)


def test_correlation_result_field_set_is_exact() -> None:
    assert set(CorrelationResult.model_fields) == {
        "group_id", "severity", "sources", "event_ids", "alert_ids",
        "shared_keys", "window_start", "window_end", "time_deltas",
        "rule_ids", "explanations", "window_seconds",
    }
