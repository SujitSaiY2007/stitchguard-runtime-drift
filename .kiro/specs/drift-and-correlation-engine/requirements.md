# Requirements Document

## Introduction

This feature implements StitchGuard's runtime drift detection and cross-source correlation in the existing stubs `core/baseline_detector.py`, `core/sliding_window.py` and `core/correlation_engine.py`. It realizes SPEC-04 (SG-04.1 to SG-04.7) using the contracts in `core/event_schema.py`, which this feature leaves unchanged. Any later need to change that file must be justified in the design document.

The engine is deterministic and works on event time only. It has three parts:

1. A baseline detector that compares each metric to explicit warning and critical thresholds from a `BaselineRule` table in `config.py` and emits `DriftAlert` records.
2. A streaming 60-second event-time sliding window with inclusive bounds, a late-events list, and idempotent handling of duplicate event IDs.
3. A batch correlation engine that sorts input by `(timestamp, event_id)`, groups alerting events only when they share an entity key within a 60-second span, and returns frozen `CorrelationResult` records. Temporal proximity alone never links events.

Bad input never crashes the caller. Conflicting duplicate event IDs are recorded in a conflicts list, late events are reported in a late-events list, and events with an invalid metric value are recorded in an invalid-events list. None of them is dropped silently. The Drift_Detector itself still raises `ValueError` for an invalid metric value, and the correlation pipeline catches that error per event.

All result models serialise to JSON-safe data with `model_dump(mode="json")`, because the UI exports them.

Correlation is a hypothesis, not proof of cause. Incident construction (SPEC-05) is out of scope. This feature only produces evidence groups for it.

### Baseline rules (reference values)

The default thresholds describe what a healthy runtime looks like and are defined in `config.py`. They are not tuned to, and do not reference, any scenario or fixture. Each rule in the `config.py` table carries the one-line rationale shown below.

| Rule_ID | Event type | Metric | Unit | Baseline | Warning | Critical | Rationale |
|---|---|---|---|---|---|---|---|
| BL-PROC-CPU | process | cpu_pct | percent | 15 | 60 | 85 | A healthy service idles at low CPU, and sustained use above 60% leaves little headroom. |
| BL-PROC-SPAWN | process | spawn_count | processes per sample | 1 | 5 | 10 | A healthy service starts about one child process per sample, and bursts of five or more indicate unusual fan-out. |
| BL-NET-CONN | network | connection_count | connections | 4 | 20 | 40 | A healthy service holds a handful of connections, and dozens indicate scanning or leakage. |
| BL-NET-BYTES | network | bytes_out | bytes per sample | 6000 | 250000 | 800000 | Healthy egress is a few kilobytes per sample, and hundreds of kilobytes indicate bulk transfer. |
| BL-HB-LATENCY | heartbeat | latency_ms | milliseconds | 50 | 200 | 1000 | A healthy heartbeat answers within tens of milliseconds, and a second of delay indicates a stalled service. |
| BL-HB-MISSES | heartbeat | consecutive_misses | count | 0 | 1 | 3 | A healthy service never misses a heartbeat, so any miss is drift and three misses indicate an unresponsive service. |

A metric value at or above a threshold crosses that threshold (the comparison is inclusive).

### Severity ladder

The `Severity` enum in `core/event_schema.py` defines the members `INFO` ("info"), `WARNING` ("warning"), `HIGH` ("high") and `CRITICAL` ("critical"). The group severity uses `WARNING`, `HIGH` and `CRITICAL` from this existing enum, so no schema change is needed.

| Distinct alerting Sources in group | Critical alert present | Group severity |
|---|---|---|
| 1 | any | warning (single-source cap) |
| 2 | no | high |
| 2 | yes | critical |
| 3 or more | any | critical |

## Glossary

- **Drift_Detector**: The component in `core/baseline_detector.py` that evaluates events against Baseline_Rules and produces `DriftAlert` records.
- **Baseline_Rule**: A frozen `BaselineRule` record in `config.py` with a Rule_ID, event type, metric name, unit, baseline value, warning threshold, critical threshold and one-line rationale.
- **Rule_ID**: The stable identifier of a Baseline_Rule or correlation rule, for example `BL-NET-BYTES`.
- **Sliding_Window**: The streaming component in `core/sliding_window.py` that retains events by event time.
- **Correlation_Engine**: The component in `core/correlation_engine.py` whose batch entry point `correlate_events` groups alerting events.
- **Event_Time**: The `timestamp` field of a `NormalizedEvent`, in UTC. Processing time and wall-clock time are never used.
- **Watermark**: The greatest Event_Time the Sliding_Window has accepted so far (the latest anchor).
- **Window_Duration**: The configured window length in seconds. The default is 60 and equals `CORRELATION_WINDOW_SECONDS` in `config.py`.
- **Entity_Link**: The relationship that permits two events to be correlated. It holds when both events have the same `host_id` and either the same `service_id` or `process_id` values that the Process_Map maps to the same process entity.
- **Process_Map**: An injectable mapping from a `(host_id, process_id)` pair to a canonical process entity. A `process_id` on its own host maps to itself when no mapping entry exists.
- **Source**: The `source` field of a `NormalizedEvent`, for example `process-collector`.
- **Alerting_Event**: An event that has at least one `DriftAlert` of warning or critical severity.
- **Evidence_Group**: A set of Alerting_Events that share an Entity_Link and whose Event_Time span is at most the Window_Duration.
- **CorrelationResult**: The frozen model returned for one Evidence_Group. It holds `group_id`, `severity`, `sources`, `event_ids`, `alert_ids`, `shared_keys`, `window_start`, `window_end`, `time_deltas`, `rule_ids` and `explanations`.
- **CorrelationReport**: The frozen return value of `correlate_events`. It holds the tuple of CorrelationResults, the Late_Events list, the Conflicts list and the Invalid_Events list (field `invalid_events`).
- **Shared_Keys**: The `host_id`, `service_id` and Process_Map entity values that all events in an Evidence_Group have in common.
- **Time_Deltas**: For each Entity_Link between a group member and the nearest earlier group member it is linked to, the pair of event IDs and the number of seconds between their Event_Times.
- **Late_Event**: In the Sliding_Window, an event whose Event_Time is earlier than the Watermark minus the Window_Duration. In `correlate_events`, an event whose Event_Time is earlier than the latest input Event_Time minus the Window_Duration.
- **Conflict**: A record of an input event whose `event_id` equals an earlier event but whose payload differs. It holds the event ID, the names of the differing fields and the position of the rejected occurrence.
- **Invalid_Event**: An input event for which the Drift_Detector raised a `ValueError` because a metric value required by a matching Baseline_Rule is not an `int` or `float`.
- **Invalid_Event_Entry**: A frozen record in the Invalid_Events list. It holds the `event_id` and a `reason` string that carries the message of the `ValueError`.
- **JSON_Dump**: The result of calling `model_dump(mode="json")` on a model, which holds only JSON-safe types: datetimes as ISO 8601 strings, enums as their values, tuples as lists and mappings as objects.
- **TimeDelta**: The frozen record that holds one entry of `time_deltas`: the earlier event ID, the later event ID and the seconds between their Event_Times.
- **Scenario_File**: A JSONL fixture in `scenarios/`.

## Requirements

### Requirement 1: Baseline Drift Detection

**User Story:** As a security analyst, I want each runtime metric compared with explicit baseline rules, so that drift is detected with thresholds I can read and test.

#### Acceptance Criteria

1. THE project SHALL define the Baseline_Rule table in `config.py` as an immutable tuple of `BaselineRule` records for cpu_pct, spawn_count, connection_count, bytes_out, latency_ms and consecutive_misses, with the baseline, warning and critical values in the reference table.
2. THE `config.py` table SHALL give each Baseline_Rule a one-line rationale that describes healthy runtime behavior.
3. THE Drift_Detector SHALL use the `config.py` table as its default rules and SHALL contain no threshold literals.
4. THE Drift_Detector SHALL contain no condition that references a Scenario_File name, a `scenario_id` attribute or a fixture path.
5. WHERE a caller supplies its own Baseline_Rule tuple, THE Drift_Detector SHALL evaluate events against the supplied rules instead of the defaults.
6. WHEN a Baseline_Rule is constructed with a warning threshold below its baseline value or a critical threshold below its warning threshold, THE `BaselineRule` constructor SHALL raise a `ValueError` that names the Rule_ID.
7. WHEN an event type and metric match a Baseline_Rule and the metric value is below the warning threshold, THE Drift_Detector SHALL return no alert for that rule.
8. WHEN a metric value is at or above the warning threshold and below the critical threshold, THE Drift_Detector SHALL return one `DriftAlert` with severity `warning`.
9. WHEN a metric value is at or above the critical threshold, THE Drift_Detector SHALL return one `DriftAlert` with severity `critical`.
10. THE Drift_Detector SHALL set the `deviation_score` of each `DriftAlert` to the observed value minus the baseline value, divided by the critical threshold minus the baseline value, with a minimum of 0.
11. THE Drift_Detector SHALL populate each `DriftAlert` with the Rule_ID, the observed value, the baseline value, the source event type, the triggering event ID, the `host_id`, `service_id`, `process_id` of the event, and a description that names the metric, unit and crossed threshold.
12. THE Drift_Detector SHALL derive each `alert_id` deterministically from the Rule_ID and the event ID, and SHALL derive `created_at` from the event timestamp.
13. WHEN the same event and rules are evaluated more than once, THE Drift_Detector SHALL return equal alerts in the same order each time, ordered by Rule_ID.
14. IF an event lacks a metric required by a matching Baseline_Rule, THEN THE Drift_Detector SHALL skip that rule and return no alert for it.
15. IF a metric value required by a matching Baseline_Rule is not an `int` or `float` (a `bool` or `str` counts as invalid), THEN THE Drift_Detector SHALL raise a `ValueError` that names the Rule_ID, the metric and the event ID. The Drift_Detector SHALL keep raising this error to its direct callers, and the handling of the error in the correlation pipeline is specified in Requirement 3, criteria 15 to 19.
16. THE Drift_Detector SHALL select rules by event type and metric name only.

### Requirement 2: Streaming Event-Time Sliding Window

**User Story:** As a security analyst, I want a 60-second event-time window with defined boundaries, so that streaming evidence retention is predictable and reproducible.

#### Acceptance Criteria

1. WHEN an event is added, THE Sliding_Window SHALL retain it in the snapshot if its Event_Time is no earlier than the Watermark minus the Window_Duration.
2. THE Sliding_Window SHALL treat both bounds as inclusive: an event whose Event_Time equals the Watermark minus the Window_Duration is retained, and an event whose Event_Time equals the Watermark is retained.
3. WHEN the Watermark advances, THE Sliding_Window SHALL remove every retained event whose Event_Time is earlier than the new Watermark minus the Window_Duration.
4. THE Sliding_Window SHALL return snapshots as immutable tuples ordered by Event_Time ascending, with ties broken by `event_id` ascending.
5. WHEN an event arrives with an Event_Time earlier than the current Watermark, THE Sliding_Window SHALL insert the event at its Event_Time position if it satisfies criterion 1, regardless of arrival order.
6. IF an event arrives that is a Late_Event, THEN THE Sliding_Window SHALL leave the snapshot unchanged and append the event to a readable Late_Events list that holds the full event, so that the event remains available to the caller.
7. WHEN an event is added whose `event_id` is already retained and whose payload is identical, THE Sliding_Window SHALL leave the snapshot unchanged.
8. IF an event is added whose `event_id` equals a retained event but whose payload differs, THEN THE Sliding_Window SHALL keep the first payload, leave the snapshot unchanged, append a Conflict to a readable Conflicts list and raise no exception.
9. FOR ALL sets of events whose Event_Times lie within one Window_Duration of the greatest Event_Time, THE Sliding_Window SHALL produce the same final snapshot regardless of the order in which the events are added.
10. THE Sliding_Window SHALL return the same tuple from `add` as `snapshot` returns immediately afterward.
11. IF the Window_Duration is less than 1, THEN THE Sliding_Window SHALL raise a `ValueError`.
12. THE Sliding_Window SHALL read no wall-clock time, SHALL start no threads and SHALL hold no module-level mutable state.
13. THE latest-anchor window with the Late_Events list SHALL apply to the Sliding_Window only and SHALL NOT filter events in `correlate_events`.

### Requirement 3: Batch Entity-Based Correlation

**User Story:** As a security analyst, I want events correlated only when they share real entity keys and fall within one 60-second span, so that unrelated hosts or services are never merged because their timestamps are close.

#### Acceptance Criteria

1. WHEN `correlate_events` is called, THE Correlation_Engine SHALL sort the input events by `(timestamp, event_id)` before grouping, so that any arrival order gives identical output.
2. THE Correlation_Engine SHALL form each Evidence_Group only from Alerting_Events that share an Entity_Link.
3. THE Correlation_Engine SHALL keep the span from the earliest to the latest Event_Time of every Evidence_Group at most the Window_Duration, with a span of exactly the Window_Duration permitted.
4. WHEN an Alerting_Event has an Event_Time more than the Window_Duration after the earliest Event_Time of every open Evidence_Group with which it has an Entity_Link, THE Correlation_Engine SHALL start a new Evidence_Group with that event.
5. IF two events have different `host_id` values, THEN THE Correlation_Engine SHALL place them in different Evidence_Groups, whatever their Event_Times.
6. IF two events share a `host_id` but have different `service_id` values and the Process_Map maps their `process_id` values to different process entities, THEN THE Correlation_Engine SHALL place them in different Evidence_Groups.
7. WHERE the Process_Map maps the `process_id` values of two events on the same host to one process entity, THE Correlation_Engine SHALL link the events even if their `service_id` values differ.
8. THE Correlation_Engine SHALL select events and rules from data fields only and SHALL NOT use a Scenario_File name, a `scenario_id` attribute or a fixture path in any condition.
9. WHEN `correlate_events` receives events with duplicate `event_id` values and identical payloads, THE Correlation_Engine SHALL keep one copy, ignore the others and count each event ID once.
10. IF `correlate_events` receives two events with the same `event_id` and different payloads, THEN THE Correlation_Engine SHALL keep the payload that appears first in the input sequence, record a Conflict in the Conflicts list of the CorrelationReport and raise no exception.
11. WHEN `correlate_events` receives an event that is a Late_Event, THE Correlation_Engine SHALL still use the event for grouping and SHALL list its event ID in the Late_Events list of the CorrelationReport.
12. THE Correlation_Engine SHALL return the same CorrelationReport for every permutation of the input events and alerts whose duplicate `event_id` values have identical payloads.
13. THE Correlation_Engine SHALL order CorrelationResults by `window_start` and then by the first event ID, and SHALL order event IDs inside a group by Event_Time and then by `event_id`.
14. THE Correlation_Engine SHALL order the Late_Events list, the Conflicts list and the Invalid_Events list by event ID.
15. WHEN `correlate_events` evaluates an event with the Drift_Detector and the Drift_Detector raises a `ValueError` under Requirement 1.15, THE Correlation_Engine SHALL catch the error for that event, append an Invalid_Event_Entry holding the event ID and the error message as `reason` to the Invalid_Events list of the CorrelationReport, and continue processing the remaining events.
16. THE Correlation_Engine SHALL exclude every Invalid_Event from all Evidence_Groups, from the source count, from the Late_Events list and from the determination of the latest input Event_Time, and SHALL ignore any supplied alert that refers to an Invalid_Event.
17. THE Correlation_Engine SHALL keep the Invalid_Events list separate from the Conflicts list, so that an event ID appears in the Conflicts list only for a payload conflict and in the Invalid_Events list only for an invalid metric value.
18. THE Correlation_Engine SHALL record each event ID at most once in the Invalid_Events list, even when the input contains identical duplicates of the invalid event.
19. WHEN `correlate_events` receives input in which some or all events are Invalid_Events, THE Correlation_Engine SHALL return a CorrelationReport and raise no exception.
20. WHERE a caller supplies no alerts to `correlate_events`, THE Correlation_Engine SHALL derive the alerts by calling the Drift_Detector once per event.

### Requirement 4: Multi-Source Severity Ladder

**User Story:** As a security analyst, I want group severity to rise with the number of independent alerting sources, so that one noisy sensor cannot raise a critical incident.

#### Acceptance Criteria

1. THE Correlation_Engine SHALL assign each group a severity from the existing `Severity` enum in `core/event_schema.py`, using only the members `WARNING`, `HIGH` and `CRITICAL`.
2. WHEN an Evidence_Group has Alerting_Events from exactly one distinct Source, THE Correlation_Engine SHALL assign the severity `WARNING`, even if an alert in the group has severity `critical`.
3. WHEN an Evidence_Group has Alerting_Events from exactly two distinct Source values and no alert has severity `critical`, THE Correlation_Engine SHALL assign the severity `HIGH`.
4. WHEN an Evidence_Group has Alerting_Events from exactly two distinct Source values and at least one alert has severity `critical`, THE Correlation_Engine SHALL assign the severity `CRITICAL`.
5. WHEN an Evidence_Group has Alerting_Events from three or more distinct Source values, THE Correlation_Engine SHALL assign the severity `CRITICAL`.
6. WHEN an event has no alert of warning or critical severity, THE Correlation_Engine SHALL exclude the event from every Evidence_Group and from the source count.
7. WHEN the input contains no Alerting_Event, THE Correlation_Engine SHALL return a CorrelationReport with no CorrelationResults.
8. THE Correlation_Engine SHALL list in each CorrelationResult the distinct Sources that counted toward the severity decision.
9. WHEN an Evidence_Group contains Alerting_Events of process, network and heartbeat event types that satisfy the Entity_Link and the Window_Duration, THE Correlation_Engine SHALL include all three types in one group that is available to incident construction.

### Requirement 5: Explainable Correlation Results

**User Story:** As a security analyst, I want every correlation result to explain itself in plain English, so that I can verify why events were linked.

#### Acceptance Criteria

1. THE Correlation_Engine SHALL return one CorrelationResult per Evidence_Group, inside a CorrelationReport.
2. THE CorrelationResult SHALL be a frozen model with the fields `group_id`, `severity`, `sources`, `event_ids`, `alert_ids`, `shared_keys`, `window_start`, `window_end`, `time_deltas`, `rule_ids` and `explanations`.
3. THE Correlation_Engine SHALL derive `group_id` deterministically from the first event ID and `window_start` of the group.
4. THE Correlation_Engine SHALL set `window_start` and `window_end` to the earliest and latest Event_Time of the group.
5. THE Correlation_Engine SHALL record in `time_deltas` one entry per Entity_Link between a group member and the nearest earlier member it is linked to, holding both event IDs and the seconds between their Event_Times.
6. THE Correlation_Engine SHALL list the `rule_ids` in ascending order without duplicates, and SHALL include correlation rule IDs (the Entity_Link rule and the severity-ladder rule) as well as the Baseline_Rule IDs of alerts in the group.
7. THE Correlation_Engine SHALL include in `explanations` plain-English strings that state which keys the events share, which Sources alerted and why the severity was assigned.
8. THE Correlation_Engine SHALL word every explanation with the term "correlated" or "probable" and SHALL NOT use the word "caused" or "cause" as a claim of causation in any explanation.
9. THE CorrelationResult SHALL store its collections as tuples or frozen mappings, with no mutable collection fields.
10. THE Correlation_Engine SHALL record the Window_Duration used for each CorrelationResult.
11. WHEN the Correlation_Engine is given alerts whose event IDs are not among the input events, THE Correlation_Engine SHALL ignore those alerts for grouping and severity and SHALL raise no error.
12. FOR ALL CorrelationResults, THE Correlation_Engine SHALL include only event IDs that appear in the input events, with no duplicates.
13. THE Correlation_Engine SHALL return the Late_Events list, the Conflicts list and the Invalid_Events list in every CorrelationReport, using empty tuples when there are none.
14. THE CorrelationReport, CorrelationResult, Conflict, TimeDelta and Invalid_Event_Entry models SHALL each be frozen models whose JSON_Dump contains only JSON-safe types.
15. WHEN `model_dump(mode="json")` is called on a CorrelationReport, THE CorrelationReport SHALL return a mapping that `json.dumps` serialises without error, with datetimes as ISO 8601 strings, enums as their values and tuples as lists.
16. FOR ALL CorrelationReports, validating the JSON_Dump with `model_validate` SHALL produce a CorrelationReport equal to the original (round-trip property).
17. THE CorrelationReport SHALL expose the fields `results`, `late_events`, `conflicts` and `invalid_events` in its JSON_Dump, with `invalid_events` holding one object with `event_id` and `reason` per Invalid_Event_Entry.

### Requirement 6: Module Contracts and Boundaries

**User Story:** As a maintainer, I want module contracts, configuration and boundaries to stay stable, so that the engine fits the existing architecture.

#### Acceptance Criteria

1. THE Drift_Detector, Sliding_Window and Correlation_Engine SHALL use the `NormalizedEvent`, `DriftAlert` and `Severity` models from `core/event_schema.py` without modifying that file.
2. THE Drift_Detector, Sliding_Window and Correlation_Engine SHALL import no Streamlit, database, adapter or network module other than `config.py` and SHALL start no subprocess.
3. THE Correlation_Engine SHALL accept a Window_Duration parameter that defaults to `CORRELATION_WINDOW_SECONDS` from `config.py`.
4. THE project SHALL expose the default Baseline_Rule table as an immutable tuple in `config.py` and SHALL keep no mutable module-level state in the three modules.
5. THE Correlation_Engine SHALL keep the `correlate_events(events, alerts, *, window_seconds)` entry point and SHALL document in the design document the change of its return type from a list of ID tuples to a CorrelationReport.
6. WHEN a public function receives invalid arguments, THE Drift_Detector, Sliding_Window and Correlation_Engine SHALL raise an exception whose message names the offending Rule_ID, event ID or parameter, except for duplicate event IDs, which are reported as Conflicts, and except for invalid metric values inside `correlate_events`, which are reported as Invalid_Event_Entries.
7. THE Drift_Detector, Sliding_Window and Correlation_Engine SHALL include type annotations and docstrings on public functions and classes, with units documented for metrics and time values.
8. THE project SHALL pass `ruff check .` and `pytest -q` with the new tests included.

### Requirement 7: Scenario and Property Tests

**User Story:** As a maintainer, I want tests that show the expected outcome of every fixture, so that regressions in drift or correlation behavior fail in CI.

#### Acceptance Criteria

1. WHEN the `normal_runtime.jsonl` events are processed through detection and correlation, THE test suite SHALL assert that no `DriftAlert` is produced and the CorrelationReport has no CorrelationResults.
2. WHEN the `isolated_anomaly.jsonl` events are processed, THE test suite SHALL assert that the network alerts are produced only for `isolated-net-03`, that every CorrelationResult has severity `WARNING`, and that no `HIGH` or `CRITICAL` group exists.
3. WHEN the `cascading_failure.jsonl` events are processed, THE test suite SHALL assert that exactly one Evidence_Group with severity `CRITICAL` contains process, network and heartbeat evidence, that its span is at most 60 seconds, and that its Rule_IDs include at least one process, one network and one heartbeat Baseline_Rule.
4. THE test suite SHALL load Scenario_Files through the existing replay and normalizer modules and SHALL assert the documented event counts (15, 20 and 15).
5. THE test suite SHALL include a Hypothesis property test that adding the same event any number of times leaves the Sliding_Window snapshot and the CorrelationResult event IDs unchanged.
6. THE test suite SHALL include a Hypothesis property test that every retained Sliding_Window event satisfies the inclusive window bounds and that events at exactly Watermark minus Window_Duration are retained while events one second earlier are listed as Late_Events.
7. THE test suite SHALL include a Hypothesis property test that events with different `host_id` values never share an Evidence_Group, whatever their Event_Times.
8. THE test suite SHALL include a Hypothesis property test that every permutation of the same events produces an identical CorrelationReport from `correlate_events`.
9. THE test suite SHALL include unit tests for threshold boundaries (just below warning, at warning, just below critical, at critical) for each of the six Baseline_Rules.
10. THE test suite SHALL include a unit test that fails if source code of the three modules or the `config.py` rule table contains a Scenario_File name, and a test that renaming a fixture file or changing `scenario_id` attributes does not change the result.
11. THE test suite SHALL include unit tests for each row of the severity ladder, including one source with a critical alert capped at `WARNING`, two sources without a critical alert giving `HIGH`, two sources with a critical alert giving `CRITICAL`, and three sources giving `CRITICAL`.
12. THE test suite SHALL include unit tests that a conflicting duplicate event ID raises no exception, keeps the first payload and appears in the Conflicts list, in both `correlate_events` and the Sliding_Window.
13. THE test suite SHALL include unit tests that a group span of exactly 60 seconds forms one group and a span of 61 seconds starts a second group.
14. THE test suite SHALL include a unit test that no explanation string of any CorrelationResult contains the word "caused" and that each contains "correlated" or "probable".
15. THE test suite SHALL use bounded Hypothesis strategies, SHALL avoid sleeps and wall-clock time, and SHALL not suppress failing examples.
16. THE test suite SHALL include unit tests that an event with a ool or str metric value makes the Drift_Detector raise a ValueError that names the Rule_ID, the metric and the event ID, and makes correlate_events return a CorrelationReport whose Invalid_Events list holds that event ID and a reason, whose Conflicts list is empty, and that still groups the remaining valid events.
17. THE test suite SHALL include a unit test that an Invalid_Event is absent from every CorrelationResult, from the Late_Events list and from the source count, and that a report built from only Invalid_Events has no CorrelationResults.
18. THE test suite SHALL include a Hypothesis property test that every permutation of an event set containing Invalid_Events produces an identical CorrelationReport, including an identical Invalid_Events list.
19. THE test suite SHALL include a JSON round-trip test that calls model_dump(mode="json") on a CorrelationReport containing at least one CorrelationResult, one Late_Event, one Conflict and one Invalid_Event_Entry, asserts that json.dumps of the dump succeeds, and asserts that model_validate of the dump equals the original report.
20. THE test suite SHALL include a Hypothesis property test that json.dumps(report.model_dump(mode="json")) succeeds for every CorrelationReport that correlate_events returns for bounded generated events.
21. THE test suite SHALL assert for the JSON_Dump of a CorrelationResult that window_start and window_end are ISO 8601 strings, severity is a string value, and event_ids, sources and 	ime_deltas are lists.
