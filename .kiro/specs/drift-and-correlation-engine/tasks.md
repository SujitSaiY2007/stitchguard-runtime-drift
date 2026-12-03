# Implementation Plan: Drift and Correlation Engine

## Overview

Implementation language is Python (as used in the design). Tasks follow the approved order: BaselineRule table, `detect_drift`, `SlidingWindow`, `correlate_events` with result models, scenario tests, Hypothesis property tests, and a final lint and test run. `core/event_schema.py` is not modified.

Dependency handling: `core/sliding_window.py` imports `Conflict` from `core/correlation_engine.py`. Task 3.1 adds only the `Conflict` model and its differing-fields helper to `core/correlation_engine.py`, so task 3 is testable before `correlate_events` exists. Task 4.1 adds the remaining models. `correlation_engine.py` never imports `sliding_window.py`.

`BaselineRule` is defined in `config.py` and re-exported from `core/baseline_detector.py`. This avoids a circular import, because the detector imports the default table from `config.py`.

## Tasks

- [ ] 1. BaselineRule table in config.py
  - [ ] 1.1 Define `BaselineRule` and `DEFAULT_BASELINE_RULES` in `config.py`
    - Frozen dataclass with `rule_id`, `event_type`, `metric_name`, `unit`, `baseline_value`, `warning_threshold`, `critical_threshold`, `rationale`
    - `__post_init__` raises `ValueError` naming the Rule_ID when warning is below baseline or critical is below warning
    - Add the six-rule immutable tuple with the reference values and one-line rationales, with no scenario or fixture references
    - Re-export `BaselineRule` from `core/baseline_detector.py` so existing imports keep working
    - _Requirements: 1.1, 1.2, 1.6, 6.4_

  - [ ]* 1.2 Write unit tests for the rule table and validation
    - Assert the six rules, their values, non-empty rationales, and that the table is a tuple
    - Assert the two invalid orderings raise `ValueError` containing the Rule_ID
    - Put tests in `tests/test_baseline_config.py`
    - _Requirements: 1.1, 1.2, 1.6, 6.4_

- [ ] 2. detect_drift in core/baseline_detector.py
  - [ ] 2.1 Implement `detect_drift(event, rules=DEFAULT_BASELINE_RULES)`
    - Select rules by event type and metric name only, with no threshold literals and no scenario references
    - Skip rules whose metric is missing; raise `ValueError` naming Rule_ID, metric and event ID for `bool`, `str` or other non-`int`/`float` values
    - Inclusive `>=` banding for warning and critical; `deviation_score = max(0, (value - baseline) / (critical - baseline))` with the zero-denominator guard
    - Deterministic `alert_id` of the form `{rule_id}:{event_id}`, `created_at` from the event timestamp, description naming metric, unit and crossed threshold, alerts sorted by Rule_ID
    - Add type annotations and docstrings that state units
    - _Requirements: 1.3, 1.4, 1.5, 1.7, 1.8, 1.9, 1.10, 1.11, 1.12, 1.13, 1.14, 1.15, 1.16, 6.1, 6.2, 6.6, 6.7_

  - [ ]* 2.2 Write threshold boundary unit tests for all six rules
    - Just below warning, at warning, just below critical, at critical for each rule
    - Assert severity, `deviation_score` and field propagation
    - Put tests in `tests/test_baseline_detector.py`
    - _Requirements: 1.7, 1.8, 1.9, 1.10, 1.11, 7.9_

  - [ ]* 2.3 Write unit tests for detector error handling and behavior
    - Missing metric is skipped; `bool` and `str` metrics raise `ValueError` naming Rule_ID, metric and event ID
    - Custom rule tuple replaces defaults; repeated evaluation returns equal, Rule_ID-ordered alerts
    - Put tests in `tests/test_baseline_detector_errors.py`
    - _Requirements: 1.5, 1.12, 1.13, 1.14, 1.15, 7.16_

- [ ] 3. SlidingWindow in core/sliding_window.py
  - [ ] 3.1 Add the `Conflict` model to `core/correlation_engine.py`
    - Frozen `DomainModel` with `event_id`, `differing_fields: tuple[str, ...]`, `rejected_position: int` (>= 0)
    - Add a small helper that returns the sorted names of fields that differ between two events
    - Import only `event_schema.py` here, so the module has no cycle with `sliding_window.py`
    - _Requirements: 2.8, 3.10, 5.14, 6.1_

  - [ ] 3.2 Implement `SlidingWindow`
    - `__init__(window_seconds=60)` raises `ValueError` naming the parameter when below 1
    - `add` advances the watermark, checks duplicate IDs first (identical is a no-op, differing keeps the first and records a `Conflict`), then rejects late events into `late_events`, else inserts and evicts events earlier than watermark minus duration
    - `snapshot` returns a tuple sorted by `(timestamp, event_id)`; `add` returns the same tuple; expose `late_events` and `conflicts` as tuples
    - Instance-scoped state only, no wall-clock reads, no threads, no module-level mutable state
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.10, 2.11, 2.12, 2.13, 6.2, 6.6, 6.7_

  - [ ]* 3.3 Write unit tests for `SlidingWindow`
    - Inclusive bounds at watermark and watermark minus 60 seconds; one second earlier is late
    - Out-of-order insert by Event_Time, eviction on watermark advance, identical duplicate no-op
    - Conflicting duplicate raises nothing, keeps the first payload and lists a `Conflict`
    - `window_seconds < 1` raises `ValueError`
    - Put tests in `tests/test_sliding_window.py`
    - _Requirements: 2.1, 2.2, 2.3, 2.5, 2.6, 2.7, 2.8, 2.10, 2.11, 7.12_

- [ ] 4. correlate_events and result models in core/correlation_engine.py
  - [ ] 4.1 Define the remaining result models
    - `InvalidEventEntry`, `TimeDelta`, `SharedKey`, `CorrelationResult` (with `window_seconds`), `CorrelationReport` with default-empty `results`, `late_events`, `conflicts`, `invalid_events`
    - All frozen `DomainModel` subclasses with tuple collection fields and finite numbers only; add `shared_keys_mapping()` returning a read-only view
    - _Requirements: 5.2, 5.9, 5.10, 5.13, 5.14, 5.17, 6.1_

  - [ ] 4.2 Implement input de-duplication and invalid-event handling
    - Replace the stub signature with `correlate_events(events, alerts=None, *, window_seconds=CORRELATION_WINDOW_SECONDS, process_map=None, rules=DEFAULT_BASELINE_RULES) -> CorrelationReport`; raise `ValueError` naming the parameter when `window_seconds < 1`
    - Keep the first occurrence per `event_id`, ignore identical duplicates, record a `Conflict` for differing payloads (alerts de-duplicated by `alert_id`)
    - Call `detect_drift` once per de-duplicated event; catch `ValueError` and record one `InvalidEventEntry(event_id, reason=str(error))`
    - Exclude invalid events from grouping, source count, late list and latest-timestamp calculation; drop supplied alerts that refer to invalid events or to events outside the input; derive alerts from the detector when `alerts is None`
    - _Requirements: 3.9, 3.10, 3.15, 3.16, 3.17, 3.18, 3.19, 3.20, 5.11, 6.3, 6.5, 6.6_

  - [ ] 4.3 Implement alerting-event selection, late events and group formation
    - Alerting events have at least one effective warning or critical alert; all others are excluded
    - Sort by `(timestamp, event_id)`; compute Late_Events against the latest valid input timestamp minus the window, while still grouping late events
    - Entity_Link: same `host_id` and either the same `service_id` or the same Process_Map entity (`process_id` maps to itself when unmapped)
    - Attach an event to the first linked open group whose span stays within `window_seconds` (exactly equal allowed); otherwise start a new group
    - Use data fields only, with no scenario file names, `scenario_id` or fixture paths
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.11, 4.6, 4.7, 6.2_

  - [ ] 4.4 Implement severity ladder, derived fields, explanations and report assembly
    - Severity ladder: one source gives `WARNING`; two sources give `HIGH` without a critical alert and `CRITICAL` with one; three or more sources give `CRITICAL`
    - Derive `group_id`, `window_start`, `window_end`, sorted `sources`, `event_ids`, `alert_ids`, `shared_keys`, `time_deltas`, `rule_ids` (including `CORR-ENTITY-LINK` and `CORR-SEVERITY-LADDER`) and `window_seconds`
    - Build explanations from template helpers whose wording uses "correlated" or "probable" and never claims causation
    - Order results by `(window_start, first_event_id)`; sort `late_events`, `conflicts` and `invalid_events` by event ID; return empty tuples when none
    - Ensure `model_dump(mode="json")` output works with `json.dumps` and round-trips through `model_validate`
    - _Requirements: 3.13, 3.14, 4.1, 4.2, 4.3, 4.4, 4.5, 4.8, 4.9, 5.1, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.12, 5.15, 5.16, 6.7_

  - [ ]* 4.5 Write unit tests for `correlate_events`
    - One test per severity-ladder row; span of exactly 60 seconds gives one group and 61 seconds gives two
    - Different hosts never group; Process_Map linking across different services; conflicting duplicate keeps the first payload and lists a `Conflict`
    - Invalid `bool`/`str` metric lands in `invalid_events` with a reason, leaves `conflicts` empty, is absent from results, late events and source count, and valid events still group; only-invalid input gives no results; repeated invalid event is listed once
    - Late events are grouped and listed; foreign alerts ignored; explanation wording contains "correlated" or "probable" and never "caused"
    - Source-scan test that the three modules and the `config.py` rule table contain no Scenario_File name; schema test that result models are frozen with tuple collections and the exact `CorrelationResult` field set
    - Put tests in `tests/test_correlation_engine.py`
    - _Requirements: 3.3, 3.5, 3.6, 3.7, 3.10, 3.11, 3.15, 3.16, 3.17, 3.18, 3.19, 4.2, 4.3, 4.4, 4.5, 5.2, 5.8, 5.9, 5.11, 7.10, 7.11, 7.12, 7.13, 7.14, 7.16, 7.17_

  - [ ]* 4.6 Write JSON serialisation unit tests
    - Build a report with at least one result, one late event, one conflict and one invalid-event entry
    - Assert `json.dumps` of `model_dump(mode="json")` succeeds, `model_validate` of the dump equals the original, datetimes are ISO 8601 strings, severity is a string, and `event_ids`, `sources`, `time_deltas` are lists
    - Assert the dump has the keys `results`, `late_events`, `conflicts`, `invalid_events`, with `event_id` and `reason` on each invalid entry
    - Put tests in `tests/test_correlation_json.py`
    - _Requirements: 5.13, 5.14, 5.15, 5.16, 5.17, 7.19, 7.21_

- [ ] 5. Scenario tests for normal, cascading and isolated
  - [ ]* 5.1 Add a fixture-loading helper
    - Load each `scenarios/*.jsonl` through `adapters/replay_adapter.py` and `core/event_normalizer.py`, with no direct file parsing in tests
    - Assert the documented event counts: 15 for `normal_runtime`, 20 for `cascading_failure`, 15 for `isolated_anomaly`
    - Put the helper in `tests/scenario_helpers.py`
    - _Requirements: 7.4_

  - [ ]* 5.2 Write the normal runtime scenario test
    - Assert no `DriftAlert` from `detect_drift` and no `CorrelationResult` from `correlate_events`
    - Put tests in `tests/test_scenario_normal.py`
    - _Requirements: 7.1_

  - [ ]* 5.3 Write the isolated anomaly scenario test
    - Assert network alerts exist only for `isolated-net-03`, every result is `WARNING`, and no `HIGH` or `CRITICAL` group exists
    - Put tests in `tests/test_scenario_isolated.py`
    - _Requirements: 7.2_

  - [ ]* 5.4 Write the cascading failure scenario test
    - Assert exactly one `CRITICAL` group with process, network and heartbeat evidence, span at most 60 seconds, and `rule_ids` containing at least one process, one network and one heartbeat Baseline_Rule
    - Put tests in `tests/test_scenario_cascading.py`
    - _Requirements: 4.9, 7.3_

  - [ ]* 5.5 Write the scenario-independence test
    - Assert results are unchanged when fixture file names or `scenario_id` values are changed
    - Put tests in `tests/test_scenario_independence.py`
    - _Requirements: 1.4, 3.8, 7.10_

- [ ] 6. Hypothesis property tests
  - [ ]* 6.1 Create shared bounded Hypothesis strategies
    - Strategies for `BaselineRule`, `NormalizedEvent` (bounded timestamps, hosts, services, processes, sources), `DriftAlert` and event sets, including events whose rule-relevant metric is `bool` or `str`
    - Use explicit `min_value`/`max_value`, no sleeps, no wall-clock reads, and no suppression of failing examples; each property uses `@settings(max_examples=100)` and a `# Feature: drift-and-correlation-engine, Property N` comment
    - Put strategies in `tests/strategies_drift.py`
    - _Requirements: 7.15_

  - [ ]* 6.2 Write property test for BaselineRule ordering validation
    - **Property 1: BaselineRule ordering validation**
    - **Validates: Requirements 1.6**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.3 Write property test for threshold banding
    - **Property 2: Threshold banding determines alert presence and severity**
    - **Validates: Requirements 1.7, 1.8, 1.9**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.4 Write property test for deviation score
    - **Property 3: Deviation score formula and non-negativity**
    - **Validates: Requirements 1.10**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.5 Write property test for alert field propagation
    - **Property 4: Alert field propagation**
    - **Validates: Requirements 1.11**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.6 Write property test for detection determinism and ordering
    - **Property 5: Detection determinism and ordering**
    - **Validates: Requirements 1.12, 1.13**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.7 Write property test for missing metrics
    - **Property 6: Missing metric is skipped, not alerted**
    - **Validates: Requirements 1.14**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.8 Write property test for non-numeric metrics
    - **Property 7: Non-numeric metric raises a named error**
    - **Validates: Requirements 1.15, 7.16**
    - File: `tests/test_prop_detector.py`

  - [ ]* 6.9 Write property test for window inclusive bounds
    - **Property 8: Sliding window inclusive bounds**
    - **Validates: Requirements 2.1, 2.2, 7.6**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.10 Write property test for snapshot ordering
    - **Property 9: Snapshot ordering invariant**
    - **Validates: Requirements 2.4, 2.10**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.11 Write property test for late events
    - **Property 10: Late events leave the snapshot unchanged**
    - **Validates: Requirements 2.6**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.12 Write property test for duplicate idempotence
    - **Property 11: Duplicate identical payload is idempotent**
    - **Validates: Requirements 2.7, 3.9, 7.5**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.13 Write property test for conflicting duplicates in the window
    - **Property 12: Duplicate conflicting payload keeps the first and records a conflict**
    - **Validates: Requirements 2.8**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.14 Write property test for window arrival-order independence
    - **Property 13: Window order-independence (confluence)**
    - **Validates: Requirements 2.9**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.15 Write property test for window duration validation
    - **Property 14: Window duration validation**
    - **Validates: Requirements 2.11**
    - File: `tests/test_prop_window.py`

  - [ ]* 6.16 Write property test for correlation permutation invariance
    - **Property 15: Correlation permutation invariance**
    - **Validates: Requirements 3.1, 3.12, 3.14, 7.8, 7.18**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.17 Write property test for host mismatch
    - **Property 16: Entity-link requirement excludes mismatched hosts**
    - **Validates: Requirements 3.2, 3.5, 7.7**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.18 Write property test for Process_Map-aware linking
    - **Property 17: Process-map-aware entity linking**
    - **Validates: Requirements 3.6, 3.7**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.19 Write property test for group span bound
    - **Property 18: Group window span bound**
    - **Validates: Requirements 3.3, 3.4**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.20 Write property test for correlation duplicate conflicts
    - **Property 19: Correlation duplicate conflict handling**
    - **Validates: Requirements 3.10**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.21 Write property test for late events in grouping
    - **Property 20: Late events still participate in grouping**
    - **Validates: Requirements 3.11**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.22 Write property test for report ordering
    - **Property 21: Report ordering invariants**
    - **Validates: Requirements 3.13, 3.14**
    - File: `tests/test_prop_correlation_grouping.py`

  - [ ]* 6.23 Write property test for invalid-event isolation
    - **Property 22: Invalid events are isolated and never crash the pipeline**
    - **Validates: Requirements 3.15, 3.16, 3.18, 3.19, 7.17**
    - File: `tests/test_prop_correlation_invalid.py`

  - [ ]* 6.24 Write property test for separate invalid and conflict lists
    - **Property 23: Invalid events and conflicts are separate lists**
    - **Validates: Requirements 3.17**
    - File: `tests/test_prop_correlation_invalid.py`

  - [ ]* 6.25 Write property test for derived versus supplied alerts
    - **Property 24: Derived alerts match per-event detection**
    - **Validates: Requirements 3.16, 3.20**
    - File: `tests/test_prop_correlation_invalid.py`

  - [ ]* 6.26 Write property test for the severity ladder
    - **Property 25: Severity ladder by distinct source count**
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.27 Write property test for non-alerting events
    - **Property 26: Non-alerting events are excluded everywhere**
    - **Validates: Requirements 4.6, 4.7**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.28 Write property test for group field derivation
    - **Property 27: Group field derivation consistency**
    - **Validates: Requirements 4.8, 5.3, 5.4, 5.10, 5.12**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.29 Write property test for time deltas
    - **Property 28: Time delta correctness**
    - **Validates: Requirements 5.5**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.30 Write property test for rule ID coverage
    - **Property 29: Rule ID coverage and ordering**
    - **Validates: Requirements 5.6**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.31 Write property test for explanation wording
    - **Property 30: Explanation wording constraint**
    - **Validates: Requirements 5.7, 5.8**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.32 Write property test for foreign alert references
    - **Property 31: Foreign alert references are ignored safely**
    - **Validates: Requirements 5.11**
    - File: `tests/test_prop_correlation_results.py`

  - [ ]* 6.33 Write property test for JSON-safe report dumps
    - **Property 32: Report JSON dump is JSON-safe and well-shaped**
    - **Validates: Requirements 5.13, 5.14, 5.15, 5.17, 7.20**
    - File: `tests/test_prop_correlation_json.py`

  - [ ]* 6.34 Write property test for the JSON round trip
    - **Property 33: Report JSON round trip**
    - **Validates: Requirements 5.16**
    - File: `tests/test_prop_correlation_json.py`

- [ ] 7. Final checkpoint - full ruff and pytest run
  - Run `ruff check .` and `pytest -q` (single run, no watch mode) and fix any failures
  - Confirm `core/event_schema.py` is unchanged and the three modules import no Streamlit, database, adapter or network module
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 6.1, 6.2, 6.8_

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP
- Each task references specific requirements for traceability
- Property tests are split into one sub-task per design property, grouped into files by area so parallel tasks never write to the same file
- `correlate_events` changes its return type from a list of ID tuples to a `CorrelationReport`; no existing caller depends on the old shape (requirement 6.5)

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "3.1"] },
    { "id": 3, "tasks": ["3.2"] },
    { "id": 4, "tasks": ["3.3", "4.1"] },
    { "id": 5, "tasks": ["4.2"] },
    { "id": 6, "tasks": ["4.3"] },
    { "id": 7, "tasks": ["4.4"] },
    { "id": 8, "tasks": ["4.5", "4.6", "5.1"] },
    { "id": 9, "tasks": ["5.2", "5.3", "5.4", "5.5"] },
    { "id": 10, "tasks": ["6.1"] },
    { "id": 11, "tasks": ["6.2", "6.9", "6.16", "6.23", "6.26", "6.33"] },
    { "id": 12, "tasks": ["6.3", "6.10", "6.17", "6.24", "6.27", "6.34"] },
    { "id": 13, "tasks": ["6.4", "6.11", "6.18", "6.25", "6.28"] },
    { "id": 14, "tasks": ["6.5", "6.12", "6.19", "6.29"] },
    { "id": 15, "tasks": ["6.6", "6.13", "6.20", "6.30"] },
    { "id": 16, "tasks": ["6.7", "6.14", "6.21", "6.31"] },
    { "id": 17, "tasks": ["6.8", "6.15", "6.22", "6.32"] },
    { "id": 18, "tasks": ["7"] }
  ]
}
```
