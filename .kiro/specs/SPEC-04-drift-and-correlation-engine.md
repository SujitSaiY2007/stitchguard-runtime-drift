# SPEC-04 — Runtime Drift, Sliding Window, and Cross-Source Correlation

## Objective

Detect configured runtime deviations and link relevant evidence across sources using deterministic, explainable, event-time rules.

## Requirements (EARS)

- **SG-04.1:** WHEN a metric has a configured baseline and sufficient observations, THE SYSTEM SHALL calculate a documented drift result using an explicit threshold.
- **SG-04.2:** WHEN an event enters the sliding window, THE SYSTEM SHALL retain it according to event time and the configured window duration.
- **SG-04.3:** WHEN events are correlated, THE SYSTEM SHALL require an allowed shared entity relationship in addition to temporal proximity.
- **SG-04.4:** WHEN events lie outside the configured correlation window, THE SYSTEM SHALL not link them.
- **SG-04.5:** WHEN an event ID has already been processed, THE SYSTEM SHALL not duplicate its contribution to an alert or incident.
- **SG-04.6:** WHEN only one source exhibits a suspicious measurement, THE SYSTEM SHALL retain a warning-level result and SHALL NOT create a critical multi-source incident.
- **SG-04.7:** WHEN process, network, and heartbeat evidence shares the configured entity relationship and occurs within 60 seconds, THE SYSTEM SHALL make that evidence available to incident construction.

## Acceptance criteria

- [ ] Baseline and threshold inputs are explicit and testable.
- [ ] Window boundary semantics are documented (inclusive lower and upper event-time boundaries).
- [ ] Out-of-order events are handled according to an explicit event-time policy.
- [ ] Entity mismatch prevents correlation.
- [ ] Duplicate IDs are idempotent.
- [ ] Isolated anomaly fixture remains warning-only.
- [ ] Cascading failure fixture yields process/network/heartbeat evidence in one candidate incident.
- [ ] Every correlation result explains the shared keys, event-time deltas, and triggering rules.

## Architecture and data flow

`baseline_detector.py` creates typed drift alerts from normalized events and baseline configuration. `sliding_window.py` owns event-time retention and ordering. `correlation_engine.py` consumes normalized events and alerts, applies entity and source-link rules, and returns evidence groups. It does not build UI components or claim causal proof.

## Tasks

- [ ] Define baseline configuration and measurement units.
- [ ] Implement detector scoring and severity mapping.
- [ ] Implement an injectable, deterministic event-time window.
- [ ] Define allowed source combinations and entity-link policy.
- [ ] Add idempotency and out-of-order handling.
- [ ] Return explainable correlation evidence.
- [ ] Add positive, negative, boundary, and property-based tests.

## Test plan

- Normal baseline does not create a drift alert.
- A threshold-crossing metric creates the expected alert.
- Events exactly on documented window boundaries behave consistently.
- Events just outside the window do not link.
- Different host IDs do not link despite close timestamps.
- Duplicate event IDs do not inflate evidence.
- Isolated anomaly is Warning, not Critical.
- Cascading fixture creates one multi-source evidence group.
