# Design Document

## Overview

This design realizes SPEC-04 (SG-04.1–SG-04.7) by implementing three deterministic, event-time-only modules:

- `core/baseline_detector.py` — evaluates a single `NormalizedEvent` against a table of `BaselineRule` records and returns zero or more `DriftAlert` records. It raises `ValueError` for an invalid metric value.
- `core/sliding_window.py` — a streaming, event-time-anchored 60-second window (`SlidingWindow`) that tracks a watermark, retains events with inclusive bounds, and records late events and duplicate-ID conflicts without raising.
- `core/correlation_engine.py` — a batch function `correlate_events` that sorts input deterministically, links alerting events only through an explicit entity relationship within a bounded time span, assigns severity from a source-count ladder, and returns a `CorrelationReport` of frozen, explainable, JSON-safe `CorrelationResult` records. It catches the detector's `ValueError` per event and reports it as an `InvalidEventEntry`.

`config.py` gains the default `BaselineRule` tuple (with rationales) referenced by Requirement 1. `core/event_schema.py` is unchanged: `Severity`, `NormalizedEvent`, `DriftAlert` and the `DomainModel` base class already carry everything these modules need. The new result models (`Conflict`, `TimeDelta`, `SharedKey`, `InvalidEventEntry`, `CorrelationResult`, `CorrelationReport`) are defined in `core/correlation_engine.py` (see "Where models live").

All three modules remain pure and deterministic: no wall-clock reads, no threads, no module-level mutable state, and no dependency on Streamlit, the database, adapters, or scenario file names (Requirement 6).

### Design decisions at a glance

| Decision | Choice | Rationale |
|---|---|---|
| Invalid metric value | Detector raises `ValueError`; `correlate_events` catches it per event and records an `InvalidEventEntry` | Keeps the detector simple and strictly testable while the batch pipeline never crashes the UI (Requirements 1.15, 3.15–3.19) |
| Result model location | `core/correlation_engine.py` | Approved location. `sliding_window.py` imports `Conflict` from `correlation_engine.py`; `correlation_engine.py` never imports `sliding_window.py`, so there is no cycle. `event_schema.py` stays unchanged |
| Collections in results | Tuples of scalars or frozen models only | Immutability (5.9) and a lossless JSON round trip (5.16) |
| Serialisation | `model_dump(mode="json")` on frozen `DomainModel` subclasses | The UI exports results; datetimes become ISO 8601 strings, enums their values, tuples lists (5.14, 5.15) |

## Architecture

```mermaid
flowchart LR
    subgraph Input
        E[NormalizedEvent stream]
    end

    E --> BD[baseline_detector.detect_drift]
    BD --> A[DriftAlert list]
    BD -. ValueError .-> INV[InvalidEventEntry]

    E --> SW[SlidingWindow.add]
    SW --> SNAP[snapshot: tuple of events]
    SW --> LATE1[late_events]
    SW --> CONF1[conflicts]

    E -- batch --> CE[correlation_engine.correlate_events]
    A -- optional, batch --> CE
    BD -- called once per event --> CE
    CE --> CR[CorrelationReport]
    CR --> RES[results]
    CR --> LATE2[late_events]
    CR --> CONF2[conflicts]
    CR --> INV2[invalid_events]
    CR -- model_dump mode=json --> JSON[JSON-safe dict for UI export]
```

Two independent consumers of `NormalizedEvent`/`DriftAlert` exist side by side:

1. **Streaming path** (`SlidingWindow`): one event at a time, watermark-anchored. Its late/conflict semantics (Requirement 2) are local to the window and do not filter `correlate_events` (Requirement 2.13).
2. **Batch path** (`correlate_events`): the whole set of events/alerts at once, re-sorted internally, so caller order never matters (Requirement 3.1).

**Dependency direction:** `core/sliding_window.py` imports `Conflict` from `core/correlation_engine.py`. `core/correlation_engine.py` does not import `core/sliding_window.py`, which avoids a circular import. `correlate_events` does not use `SlidingWindow` internally because its late-event rule differs (latest **input** timestamp, not a running watermark). Its de-duplication and conflict detection are done by a small private helper inside `correlation_engine.py`, so no `SlidingWindow` semantics are needed there.

## Components and Interfaces

### 1. `config.py` — `BaselineRule` table

`BaselineRule` (the frozen dataclass already declared in `core/baseline_detector.py`) gains `unit: str` and `rationale: str` fields and a validating `__post_init__`:

```python
@dataclass(frozen=True)
class BaselineRule:
    rule_id: str
    event_type: str
    metric_name: str
    unit: str
    baseline_value: float
    warning_threshold: float
    critical_threshold: float
    rationale: str

    def __post_init__(self) -> None:
        if self.warning_threshold < self.baseline_value:
            raise ValueError(f"{self.rule_id}: warning_threshold below baseline_value")
        if self.critical_threshold < self.warning_threshold:
            raise ValueError(f"{self.rule_id}: critical_threshold below warning_threshold")
```

`unit` is added because Requirement 1.11 requires each `DriftAlert.description` to name the metric's unit, and the detector must contain no threshold or unit literals (1.3).

`config.py` exposes the reference table from requirements.md as an immutable tuple:

```python
DEFAULT_BASELINE_RULES: tuple[BaselineRule, ...] = (
    BaselineRule("BL-PROC-CPU", "process", "cpu_pct", "percent", 15, 60, 85,
                 "A healthy service idles at low CPU, and sustained use above 60% leaves little headroom."),
    BaselineRule("BL-PROC-SPAWN", "process", "spawn_count", "processes per sample", 1, 5, 10,
                 "A healthy service starts about one child process per sample, and bursts of five or more indicate unusual fan-out."),
    BaselineRule("BL-NET-CONN", "network", "connection_count", "connections", 4, 20, 40,
                 "A healthy service holds a handful of connections, and dozens indicate scanning or leakage."),
    BaselineRule("BL-NET-BYTES", "network", "bytes_out", "bytes per sample", 6000, 250000, 800000,
                 "Healthy egress is a few kilobytes per sample, and hundreds of kilobytes indicate bulk transfer."),
    BaselineRule("BL-HB-LATENCY", "heartbeat", "latency_ms", "milliseconds", 50, 200, 1000,
                 "A healthy heartbeat answers within tens of milliseconds, and a second of delay indicates a stalled service."),
    BaselineRule("BL-HB-MISSES", "heartbeat", "consecutive_misses", "count", 0, 1, 3,
                 "A healthy service never misses a heartbeat, so any miss is drift and three misses indicate an unresponsive service."),
)
```

The thresholds describe a healthy runtime and are not tuned to any scenario file (1.1–1.4, 6.4).

### 2. `core/baseline_detector.py` — `detect_drift`

```python
def detect_drift(
    event: NormalizedEvent,
    rules: tuple[BaselineRule, ...] = DEFAULT_BASELINE_RULES,
) -> list[DriftAlert]:
```

Algorithm:

1. Select rules where `rule.event_type == event.event_type.value`. Selection uses event type and metric name only (1.16), never `scenario_id` or source (1.4).
2. For each selected rule, look up `event.metrics.get(rule.metric_name)`.
   - Missing key: skip the rule, no alert, no error (1.14).
   - Present but not an `int`/`float`, or a `bool` (excluded explicitly because `bool` subclasses `int`), or a `str`: raise `ValueError` whose message names the rule_id, the metric and the event_id (1.15). The exception is **not** caught inside the detector. Direct callers see it; `correlate_events` handles it (see Error Handling).
3. Compare with inclusive `>=` comparisons: below warning gives no alert, `warning <= value < critical` gives `Severity.WARNING`, `value >= critical` gives `Severity.CRITICAL` (1.7–1.9).
4. For each alert compute:
   - `deviation_score = max(0.0, (value - baseline) / (critical - baseline))` (1.10). When `critical == baseline` (only possible if all three thresholds are equal), the denominator is zero. The implementation returns `0.0` if `value <= baseline`, otherwise `1.0`, so the score stays finite as `DriftAlert.deviation_score` requires.
   - `alert_id = f"{rule.rule_id}:{event.event_id}"` and `created_at = event.timestamp` (1.12).
   - `description` naming metric, unit and crossed threshold, for example `"cpu_pct reached 92.0 percent, at or above the critical threshold of 85.0 (rule BL-PROC-CPU)"`.
   - `title = rule.rule_id`, `event_ids=[event.event_id]`, and `host_id`, `service_id`, `process_id` copied from the event (1.11).
5. Return alerts sorted by `rule_id` (1.13). Every field is a pure function of `(event, rule)`, so repeated evaluation is equal and identically ordered.

A single `ValueError` aborts evaluation of that event (no partial alert list is returned). This is what makes "invalid event" a per-event, all-or-nothing classification in the batch pipeline.

### 3. `core/sliding_window.py` — `SlidingWindow`

```python
class SlidingWindow:
    def __init__(self, window_seconds: int = 60) -> None: ...
    def add(self, event: NormalizedEvent) -> tuple[NormalizedEvent, ...]: ...
    def snapshot(self) -> tuple[NormalizedEvent, ...]: ...

    @property
    def late_events(self) -> tuple[NormalizedEvent, ...]: ...
    @property
    def conflicts(self) -> tuple[Conflict, ...]: ...
```

Instance-scoped state only (2.12): `_retained: dict[str, NormalizedEvent]`, `_watermark: datetime | None`, `_late: list[NormalizedEvent]`, `_conflicts: list[Conflict]`, and an add-call counter used as the `rejected_position`.

`add(event)`:

1. Advance `_watermark` to `event.timestamp` if it is greater (or the watermark is `None`).
2. `lower_bound = watermark - timedelta(seconds=window_seconds)`.
3. **Duplicate ID check** (identity before timeliness): if `event.event_id` is retained, identical payload (`model_dump()` equality) leaves the snapshot unchanged (2.7). A differing payload keeps the first, appends a `Conflict(event_id, differing_fields, rejected_position)` and raises nothing (2.8).
4. **Retention check**: if `event.timestamp < lower_bound`, append the full event to `_late`, leave `_retained` unchanged (2.6).
5. Otherwise insert into `_retained` and evict every retained event with `timestamp < lower_bound` (2.3).
6. Return `snapshot()`.

`snapshot()` returns `tuple(sorted(_retained.values(), key=lambda e: (e.timestamp, e.event_id)))` (2.4, 2.10). The only rejection condition is `timestamp < lower_bound`, so both bounds are inclusive (2.1, 2.2). `__init__` raises `ValueError` for `window_seconds < 1` (2.11). Out-of-order arrivals inside the window are inserted by Event_Time (2.5), and the final snapshot is order-independent (2.9).

### 4. Where models live: `core/correlation_engine.py`

All result models subclass `DomainModel` from `event_schema.py`, which supplies `frozen=True`, `extra="forbid"` and `str_strip_whitespace=True`. The config is not strict, so `model_validate` of a JSON-mode dump coerces ISO 8601 strings to `datetime`, enum values to `Severity` and lists to tuples. That coercion is what makes the round trip in Requirement 5.16 work.

```python
class Conflict(DomainModel):
    """A rejected duplicate event_id whose payload differs from the first-seen payload."""
    event_id: Identifier
    differing_fields: tuple[str, ...]
    rejected_position: int = Field(ge=0)          # 0-based position of the rejected occurrence

class InvalidEventEntry(DomainModel):
    """An event excluded because a metric value required by a matching rule is not an int or float."""
    event_id: Identifier
    reason: str                                    # message of the detector's ValueError

class TimeDelta(DomainModel):
    earlier_event_id: Identifier
    later_event_id: Identifier
    delta_seconds: float = Field(ge=0, allow_inf_nan=False)   # seconds

class SharedKey(DomainModel):
    key: Identifier                                # host_id | service_id | process_entity
    value: Identifier

class CorrelationResult(DomainModel):
    group_id: Identifier
    severity: Severity                             # WARNING | HIGH | CRITICAL only
    sources: tuple[Identifier, ...]
    event_ids: tuple[Identifier, ...]
    alert_ids: tuple[Identifier, ...]
    shared_keys: tuple[SharedKey, ...]
    window_start: datetime                         # UTC, Event_Time
    window_end: datetime                           # UTC, Event_Time
    time_deltas: tuple[TimeDelta, ...]
    rule_ids: tuple[Identifier, ...]
    explanations: tuple[str, ...]
    window_seconds: int = Field(ge=1)

class CorrelationReport(DomainModel):
    results: tuple[CorrelationResult, ...] = ()
    late_events: tuple[Identifier, ...] = ()
    conflicts: tuple[Conflict, ...] = ()
    invalid_events: tuple[InvalidEventEntry, ...] = ()
```

Design notes:

- **No dict fields.** `frozen=True` only blocks attribute reassignment, so a `dict` or `Mapping` field would still be mutable in place. `shared_keys` is therefore a tuple of `SharedKey` models rather than a mapping. A helper `CorrelationResult.shared_keys_mapping()` returns a `types.MappingProxyType` view on demand for callers that want lookup.
- **Why `SharedKey` and not `tuple[tuple[str, str], ...]`.** A pair-of-pairs dumps to a list of two-element lists, which is ambiguous to UI consumers. A named model dumps to `{"key": ..., "value": ...}`.
- **Dependency direction.** `SlidingWindow` and `correlate_events` both produce `Conflict`. The models live in `correlation_engine.py`, and `sliding_window.py` imports `Conflict` from it. `correlation_engine.py` imports only `event_schema.py`, `baseline_detector.py` and `config.py`, never `sliding_window.py`, so the import graph is acyclic. `event_schema.py` stays unchanged, so no justification for editing it is needed.
- **`InvalidEventEntry` vs `Conflict`.** The two lists are separate by type and by field (`invalid_events` vs `conflicts`). An ID is in `conflicts` only for a payload conflict and in `invalid_events` only for an invalid metric value (3.17).
- **Report fields always present.** Each list field defaults to `()`, so the JSON dump always carries `results`, `late_events`, `conflicts` and `invalid_events` (5.13, 5.17).

#### JSON-safe serialisation

`report.model_dump(mode="json")` produces only JSON-safe types, with no custom serializers:

| Python field type | JSON dump |
|---|---|
| `datetime` (UTC) | ISO 8601 string |
| `Severity` (`StrEnum`) | its string value, for example `"critical"` |
| `tuple[...]` | list |
| nested frozen models (`TimeDelta`, `SharedKey`, `Conflict`, `InvalidEventEntry`, `CorrelationResult`) | object |
| `float` / `int` / `str` | unchanged (`delta_seconds` is finite by construction) |

`json.dumps(report.model_dump(mode="json"))` therefore succeeds (5.15), and `CorrelationReport.model_validate(dump)` returns a report equal to the original (5.16). Equality holds because every field is a value type (tuples, frozen models, UTC datetimes, strings, finite numbers), and `window_start`/`window_end` are normalised to UTC when built. The UI export path calls `model_dump(mode="json")` and never touches model internals.

### 5. `core/correlation_engine.py` — `correlate_events`

**Signature change** (Requirement 6.5). The stub currently returns `list[tuple[str, ...]]`. The new signature is:

```python
def correlate_events(
    events: Sequence[NormalizedEvent],
    alerts: Sequence[DriftAlert] | None = None,
    *,
    window_seconds: int = CORRELATION_WINDOW_SECONDS,
    process_map: Mapping[tuple[str, str], str] | None = None,
    rules: tuple[BaselineRule, ...] = DEFAULT_BASELINE_RULES,
) -> CorrelationReport:
```

The return type changes from a list of ID tuples to a `CorrelationReport`, because Requirement 5 needs `severity`, `sources`, `shared_keys`, `time_deltas`, `rule_ids`, `explanations` and the late/conflict/invalid lists, none of which a bare tuple of IDs can carry. No existing caller depends on the old shape (the function currently raises `NotImplementedError`, and no call site exists in the repository), so no compatibility shim is needed.

- `alerts=None` means "no alerts supplied": alerts are derived by the detector (3.20). An explicit empty sequence means "supplied, none". The requirement's `correlate_events(events, alerts, *, window_seconds)` form still works because `alerts` stays the second positional parameter.
- `process_map` is the injectable Process_Map. When absent, a `process_id` maps to itself on its own host.
- `rules` is forwarded to `detect_drift` so callers with custom rules behave consistently (1.5).
- `window_seconds < 1` raises `ValueError` naming the parameter (6.6).

**Algorithm**:

1. **De-duplicate events by `event_id`** (3.9, 3.10). Walk the input in original order. Keep the first occurrence of each ID. For a later occurrence with an identical payload, ignore it. For a differing payload, record a `Conflict(event_id, differing_fields, position_in_input)` and raise nothing. The first payload is the only one used downstream. Alerts are de-duplicated the same way by `alert_id`, with conflicts recorded under the alert's ID.
2. **Classify events with the detector, once per event** (3.15, 3.20). For each de-duplicated event, call `detect_drift(event, rules)`:
   - On success, keep the returned alerts as the event's *derived* alerts.
   - On `ValueError`, catch it, append `InvalidEventEntry(event_id, reason=str(error))`, and continue with the next event. Because step 1 already collapsed duplicates, each invalid event ID is recorded at most once (3.18).
   - The detector is always called to establish validity, even when the caller supplies alerts, because validity is a property of the event's metrics rather than of the supplied alerts. Supplied alerts replace the derived alerts only for grouping and severity.
3. **Remove Invalid_Events from the pipeline** (3.16). The valid events are the de-duplicated events minus invalid ones. From here on, invalid events do not appear in grouping, source counts, the Late_Events list or the latest-input-timestamp calculation. Any supplied alert whose `event_ids` reference an invalid event is dropped.
4. **Select the effective alerts.** If `alerts is None`, use the derived alerts from step 2. Otherwise use the supplied (de-duplicated) alerts, dropping any whose `event_ids` are not all among the valid events (5.11, 3.16). Ignored alerts raise no error.
5. **Determine alerting events**: a valid event with at least one effective alert of severity `WARNING` or `CRITICAL` that references it (Glossary "Alerting_Event"). All other events are excluded from grouping and the source count (4.6).
6. **Sort** alerting events by `(timestamp, event_id)` (3.1). This single sort makes the later steps independent of input order.
7. **Late_Events**: `latest = max(timestamp)` over the **valid** de-duplicated events. An alerting event is late when `timestamp < latest - window_seconds`. Late event IDs are sorted by event ID (3.14). Late events are still grouped (2.13, 3.11).
8. **Group formation** (Entity_Link plus span):
   - Keep a list of open groups, each with `host_id`, the set of `service_id`s and resolved process entities seen so far, and its earliest timestamp.
   - For each alerting event in sorted order:
     a. An Entity_Link to a group exists when `event.host_id == group.host_id` and either `event.service_id` is in the group's service set, or the process entity of `(host_id, process_id)` (via `process_map`, defaulting to itself) is in the group's entity set (3.2, 3.5–3.7).
     b. Among linked groups with `event.timestamp - group.earliest <= window_seconds` (3.3), attach the event to the first such group in group start order.
     c. If no linked group qualifies (no link, or every linked group's span would exceed the window), start a new group (3.4).
   - Because events are processed in ascending time, a group whose span is already exceeded for the current event is exceeded for every later event, so no explicit close step is needed. A group may be a single event; every alerting event ends in exactly one group.
9. **Per-group derived fields**:
   - `sources`: sorted distinct `source` values of member events (4.8).
   - **Severity ladder** (Requirement 4):

     | distinct sources | critical alert present | severity |
     |---|---|---|
     | 1 | any | WARNING |
     | 2 | no | HIGH |
     | 2 | yes | CRITICAL |
     | 3 or more | any | CRITICAL |

   - `window_start` / `window_end`: min / max member timestamp (5.4).
   - `group_id = f"{first_event_id}:{window_start.isoformat()}"` using the earliest `(timestamp, event_id)` member (5.3).
   - `event_ids`: member IDs sorted by `(timestamp, event_id)` (3.13, 5.12).
   - `alert_ids`: sorted distinct IDs of the group's member alerts.
   - `shared_keys`: `host_id` always, plus `service_id` when all members share one, plus `process_entity` when all members resolve to one, stored as `SharedKey` entries sorted by key.
   - `time_deltas`: for each member except the earliest, the nearest earlier member it has a direct Entity_Link to (same rule as step 8a), recorded as `TimeDelta(earlier_id, later_id, seconds)` (5.5).
   - `rule_ids`: sorted, de-duplicated union of `{"CORR-ENTITY-LINK", "CORR-SEVERITY-LADDER"}` and every Baseline `rule_id` of member alerts (5.6).
   - `explanations`: two or three plain-English sentences built by shared template helpers (`_explain_keys`, `_explain_sources`, `_explain_severity`). Example: "These events are correlated because they share host_id=stitchguard-host-01 and service_id=checkout-worker." Every sentence contains "correlated" or "probable" and none claims causation (5.7, 5.8). Using templates makes the constraint structural.
   - `window_seconds`: the parameter value (5.10).
10. **Order and return**: `results` sorted by `(window_start, first_event_id)` (3.13). `late_events`, `conflicts` and `invalid_events` are each sorted by event ID (3.14). Empty lists are `()` (5.13). Return `CorrelationReport(results, late_events, conflicts, invalid_events)`.

The whole pipeline is a pure function of the de-duplicated, sorted input plus `window_seconds`, `process_map` and `rules`. This gives permutation invariance (3.1, 3.12) including for inputs that contain invalid events, since invalid classification depends only on each event's own payload and the lists are sorted by ID before return.

**Interaction of duplicates and invalid events.** De-duplication runs first, so the first payload decides validity. If the first payload of an ID is invalid and a later payload differs, the report holds one `Conflict` and one `InvalidEventEntry` for that ID. Each list reflects its own cause, and the ID is processed once. If the first payload is valid and a later conflicting payload would have been invalid, only the `Conflict` is recorded, because the rejected payload is never evaluated.

## Data Models

```mermaid
classDiagram
    class NormalizedEvent
    class DriftAlert
    class BaselineRule {
      +rule_id: str
      +event_type: str
      +metric_name: str
      +unit: str
      +baseline_value: float
      +warning_threshold: float
      +critical_threshold: float
      +rationale: str
    }
    class Conflict {
      +event_id: str
      +differing_fields: tuple
      +rejected_position: int
    }
    class InvalidEventEntry {
      +event_id: str
      +reason: str
    }
    class TimeDelta {
      +earlier_event_id: str
      +later_event_id: str
      +delta_seconds: float
    }
    class SharedKey {
      +key: str
      +value: str
    }
    class CorrelationResult {
      +group_id: str
      +severity: Severity
      +sources: tuple
      +event_ids: tuple
      +alert_ids: tuple
      +shared_keys: tuple~SharedKey~
      +window_start: datetime
      +window_end: datetime
      +time_deltas: tuple~TimeDelta~
      +rule_ids: tuple
      +explanations: tuple
      +window_seconds: int
    }
    class CorrelationReport {
      +results: tuple~CorrelationResult~
      +late_events: tuple
      +conflicts: tuple~Conflict~
      +invalid_events: tuple~InvalidEventEntry~
    }
    BaselineRule --> DriftAlert : produces
    NormalizedEvent --> DriftAlert : evaluated by detect_drift
    CorrelationResult --> TimeDelta
    CorrelationResult --> SharedKey
    CorrelationReport --> CorrelationResult
    CorrelationReport --> Conflict
    CorrelationReport --> InvalidEventEntry
```

`BaselineRule` stays a frozen `dataclass` (internal configuration, not an exchanged contract). All other result types are frozen Pydantic `DomainModel` subclasses with tuple collection fields, so they are immutable, hashable-by-value, and JSON-safe under `model_dump(mode="json")`.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system—essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: BaselineRule ordering validation

For all candidate `(baseline_value, warning_threshold, critical_threshold)` triples, constructing a `BaselineRule` raises `ValueError` naming the rule_id if and only if `warning_threshold < baseline_value` or `critical_threshold < warning_threshold`; otherwise construction succeeds.

**Validates: Requirements 1.6**

### Property 2: Threshold banding determines alert presence and severity

For all `BaselineRule` values and all numeric metric values, `detect_drift` returns no alert for that rule when the value is below the warning threshold, exactly one `warning`-severity alert when the value is at or above the warning threshold and below the critical threshold, and exactly one `critical`-severity alert when the value is at or above the critical threshold.

**Validates: Requirements 1.7, 1.8, 1.9**

### Property 3: Deviation score formula and non-negativity

For all alert-producing `(event, rule)` pairs, `deviation_score` equals `max(0, (observed_value - baseline_value) / (critical_threshold - baseline_value))` and is never negative.

**Validates: Requirements 1.10**

### Property 4: Alert field propagation

For all events and matching rules that produce an alert, the resulting `DriftAlert` carries the rule's `rule_id`, the event's observed metric value, the rule's `baseline_value`, the event's `event_type`, `event_id`, `host_id`, `service_id` and `process_id`, and a `description` that contains the metric name and the unit.

**Validates: Requirements 1.11**

### Property 5: Detection determinism and ordering

For all events and rule tuples, evaluating `detect_drift` twice produces equal alert lists in the same order, ascending by `rule_id`, with `alert_id` derived from the rule ID and event ID and `created_at` equal to the event timestamp.

**Validates: Requirements 1.12, 1.13**

### Property 6: Missing metric is skipped, not alerted

For all events missing a metric required by an otherwise-matching rule, `detect_drift` produces no alert for that rule and raises no error.

**Validates: Requirements 1.14**

### Property 7: Non-numeric metric raises a named error

For all events where a metric required by a matching rule holds a `bool` or `str` value, `detect_drift` raises `ValueError` whose message names the rule_id, the metric name and the event_id.

**Validates: Requirements 1.15**

### Property 8: Sliding window inclusive bounds

For all watermarks and window durations, an event at exactly `watermark - window_seconds` is retained, an event at exactly `watermark` is retained, and an event one second earlier than `watermark - window_seconds` is listed as a late event.

**Validates: Requirements 2.1, 2.2**

### Property 9: Snapshot ordering invariant

For all sequences of events added to a `SlidingWindow` in any order, `snapshot()` is sorted ascending by `(timestamp, event_id)`, and `add` returns the same tuple that `snapshot()` returns immediately afterward.

**Validates: Requirements 2.4, 2.10**

### Property 10: Late events leave the snapshot unchanged

For all events whose timestamp is earlier than the current watermark minus the window duration, adding that event leaves `snapshot()` unchanged and appends the full event to `late_events`.

**Validates: Requirements 2.6**

### Property 11: Duplicate identical payload is idempotent

For all events and all repetition counts, adding the same event to a `SlidingWindow` any number of times produces the same snapshot as adding it once, and the `CorrelationResult` event IDs from `correlate_events` are unchanged by repeating the event in the input.

**Validates: Requirements 2.7, 3.9**

### Property 12: Duplicate conflicting payload keeps the first and records a conflict

For all pairs of events sharing an `event_id` but differing in payload, adding both to a `SlidingWindow` in sequence keeps the first event's payload in the snapshot, raises no exception, and appends one `Conflict` naming the event_id and the differing fields.

**Validates: Requirements 2.8**

### Property 13: Window order-independence (confluence)

For all sets of events with unique IDs whose timestamps lie within one window duration of the greatest timestamp in the set, adding them to a `SlidingWindow` in any permutation produces the same final snapshot.

**Validates: Requirements 2.9**

### Property 14: Window duration validation

For all integers less than 1, constructing a `SlidingWindow` raises `ValueError`; for all integers at least 1, construction succeeds.

**Validates: Requirements 2.11**

### Property 15: Correlation permutation invariance

For all sets of events and alerts, including sets that contain duplicate IDs with identical payloads and events with invalid metric values, every permutation of the input produces an identical `CorrelationReport`, including identical `late_events`, `conflicts` and `invalid_events`.

**Validates: Requirements 3.1, 3.12, 3.14**

### Property 16: Entity-link requirement excludes mismatched hosts

For all pairs of alerting events with different `host_id` values, `correlate_events` never places them in the same `CorrelationResult`, regardless of their timestamps.

**Validates: Requirements 3.2, 3.5**

### Property 17: Process-map-aware entity linking

For all pairs of alerting events on the same host, they share a group only when they share a `service_id` or the Process_Map resolves their `process_id` values to the same process entity; events that share neither are placed in different groups.

**Validates: Requirements 3.6, 3.7**

### Property 18: Group window span bound

For all `CorrelationResult` groups returned by `correlate_events`, `window_end - window_start` is at most `window_seconds`, and an alerting event that would exceed that span against every group it links to starts a new group.

**Validates: Requirements 3.3, 3.4**

### Property 19: Correlation duplicate conflict handling

For all pairs of same-ID, different-payload events in the input, `correlate_events` uses the first occurrence's payload for grouping, raises no exception, and records exactly one `Conflict` per conflicting ID.

**Validates: Requirements 3.10**

### Property 20: Late events still participate in grouping

For all alerting valid events whose timestamp is more than `window_seconds` before the latest valid input timestamp, `correlate_events` still uses the event for grouping and lists its event ID in `late_events`.

**Validates: Requirements 3.11**

### Property 21: Report ordering invariants

For all `CorrelationReport` values returned by `correlate_events`, `results` is sorted by `(window_start, first_event_id)`, each result's `event_ids` is sorted by `(timestamp, event_id)`, and `late_events`, `conflicts` and `invalid_events` are each sorted by event ID.

**Validates: Requirements 3.13, 3.14**

### Property 22: Invalid events are isolated and never crash the pipeline

For all event sets in which some or all events have a `bool` or `str` value for a metric required by a matching rule, `correlate_events` returns a `CorrelationReport` without raising; every such event ID appears exactly once in `invalid_events` with a non-empty `reason`; and none of those IDs appears in any result's `event_ids`, in `late_events`, or in the source count of any result. The report's results, late events and conflicts equal those of the same input with the invalid events removed. A set made only of invalid events yields no results.

**Validates: Requirements 3.15, 3.16, 3.18, 3.19**

### Property 23: Invalid events and conflicts are separate lists

For all inputs, an event ID appears in `conflicts` only because a later occurrence had a differing payload, and in `invalid_events` only because its first-seen payload has an invalid metric value. An invalid event with no differing duplicate never appears in `conflicts`.

**Validates: Requirements 3.17**

### Property 24: Derived alerts match per-event detection

For all event sets of valid events, `correlate_events(events)` with no alerts supplied returns the same report as `correlate_events(events, alerts)` where `alerts` is the concatenation of `detect_drift(event)` for each event. Supplied alerts that refer to an invalid event are ignored.

**Validates: Requirements 3.16, 3.20**

### Property 25: Severity ladder by distinct source count

For all Evidence_Groups, the assigned severity is `WARNING` when exactly one distinct source is present (even with a critical-severity alert), `HIGH` when exactly two distinct sources are present with no critical alert, `CRITICAL` when exactly two distinct sources are present with at least one critical alert, and `CRITICAL` when three or more distinct sources are present. Only `WARNING`, `HIGH` and `CRITICAL` are ever assigned.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5**

### Property 26: Non-alerting events are excluded everywhere

For all events with no warning- or critical-severity alert, `correlate_events` excludes that event from every group's `event_ids`, `sources` and severity computation, and returns no results when the input has no alerting event.

**Validates: Requirements 4.6, 4.7**

### Property 27: Group field derivation consistency

For all `CorrelationResult` groups, `group_id` is derived from the earliest member's event ID and `window_start`; `window_start` and `window_end` equal the earliest and latest member timestamp; `sources` equals the distinct source values of member events; `event_ids` and `alert_ids` contain only IDs present in the de-duplicated valid input with no duplicates; and `window_seconds` equals the parameter passed in.

**Validates: Requirements 4.8, 5.3, 5.4, 5.10, 5.12**

### Property 28: Time delta correctness

For all `CorrelationResult` groups with more than one member, every member other than the earliest has at least one `time_deltas` entry that references an earlier linked member, and the recorded seconds equal the actual difference between their Event_Times.

**Validates: Requirements 5.5**

### Property 29: Rule ID coverage and ordering

For all `CorrelationResult` groups, `rule_ids` is sorted ascending with no duplicates and includes both fixed correlation rule IDs and every distinct Baseline_Rule ID among the group's member alerts.

**Validates: Requirements 5.6**

### Property 30: Explanation wording constraint

For all `CorrelationResult` groups, every string in `explanations` contains "correlated" or "probable" (case-insensitive), and none contains "caused" or "cause" as a causation claim.

**Validates: Requirements 5.7, 5.8**

### Property 31: Foreign alert references are ignored safely

For all alerts whose `event_ids` reference an event ID absent from the input `events`, `correlate_events` ignores that alert for grouping and severity and raises no error.

**Validates: Requirements 5.11**

### Property 32: Report JSON dump is JSON-safe and well-shaped

For all `CorrelationReport` values returned by `correlate_events` for bounded generated events, `json.dumps(report.model_dump(mode="json"))` succeeds; the dump has the keys `results`, `late_events`, `conflicts` and `invalid_events` (empty lists when none); each result's `window_start` and `window_end` are ISO 8601 strings, `severity` is a string value, and `event_ids`, `sources` and `time_deltas` are lists; and each `invalid_events` item is an object with `event_id` and `reason`.

**Validates: Requirements 5.13, 5.14, 5.15, 5.17**

### Property 33: Report JSON round trip

For all `CorrelationReport` values, including reports that contain results, late events, conflicts and invalid events, `CorrelationReport.model_validate(report.model_dump(mode="json"))` equals the original report.

**Validates: Requirements 5.16**

## Error Handling

| Condition | Module | Behavior |
|---|---|---|
| `BaselineRule` constructed with warning < baseline or critical < warning | `config.py` / `baseline_detector.py` | `ValueError` naming the `rule_id` (1.6) |
| Event missing a metric a matched rule needs | `baseline_detector.py` | Skip that rule; no alert, no error (1.14) |
| Metric value is `bool`/`str` (not `int`/`float`) where a matched rule expects a number | `baseline_detector.py` | `ValueError` naming rule_id, metric and event_id, raised to the direct caller (1.15) |
| Same invalid metric value inside `correlate_events` | `correlation_engine.py` | Caught per event; `InvalidEventEntry(event_id, reason=str(error))` appended once per ID; event excluded from groups, source count, late list and latest-timestamp calculation; processing continues; no exception (3.15–3.19) |
| `SlidingWindow(window_seconds < 1)` | `sliding_window.py` | `ValueError` naming the parameter (2.11) |
| `correlate_events(window_seconds < 1)` | `correlation_engine.py` | `ValueError` naming the parameter (6.6) |
| Duplicate `event_id`, identical payload (window or batch) | both | No error; snapshot or report unchanged (2.7, 3.9) |
| Duplicate `event_id`, differing payload (window or batch) | both | No error; first payload kept; `Conflict` recorded (2.8, 3.10) |
| Event earlier than retention bound (window) or latest valid input minus window (batch) | both | No error; late-events entry. Excluded from the window snapshot but still used for batch grouping (2.6, 3.11) |
| Alert referencing an event ID outside the input, or an invalid event | `correlation_engine.py` | Ignored for grouping and severity; no error (5.11, 3.16) |

General principle (Requirement 6.6): every public-function error names the offending rule_id, event_id or parameter, with two exceptions that become data instead of exceptions: duplicate event IDs are reported as Conflicts, and invalid metric values inside `correlate_events` are reported as Invalid_Event_Entries. Conflicts and invalid events are kept in separate lists so each cause stays identifiable.

### Resolution of the invalid-metric question (approved)

An earlier draft left open whether `detect_drift` should raise on a non-numeric metric. The approved resolution is split by layer:

- **Detector layer:** `detect_drift` keeps raising `ValueError` (Requirement 1.15). This keeps the detector pure and easy to assert on, and it never fabricates an alert from bad data.
- **Pipeline layer:** `correlate_events` catches that `ValueError` once per event and records an `InvalidEventEntry` in `CorrelationReport.invalid_events`. The UI therefore never sees an exception from bad metrics, and a single bad event cannot stop correlation of the remaining events.

Effects of this decision:

- Invalid events are excluded from groups, source counts, the late list and the latest-timestamp anchor, so a bad event cannot change the grouping of valid events or make them appear late.
- Each invalid event ID appears at most once, even if duplicated in the input (de-duplication runs before detection).
- The detector is called once per event even when alerts are supplied, because validity is a property of the event. Supplied alerts that refer to an invalid event are ignored.
- Data-quality issues surface through the report rather than being silently dropped, in line with `coding-standards.md` ("Missing or invalid source data is surfaced and never silently fabricated").

## Testing Strategy

**Dual approach.** Property-based tests use Hypothesis (already a project dependency) for the 33 universal properties above. Each property is implemented as a **single** Hypothesis test, runs at least 100 iterations via `@settings(max_examples=100)`, and carries a comment of the form `# Feature: drift-and-correlation-engine, Property N: <property text>`. Strategies are bounded (explicit `min_value`/`max_value` for timestamps, metric values, window durations and list sizes), build valid `NormalizedEvent`, `DriftAlert` and `BaselineRule` values with the helper pattern already used in `tests/test_property_invariants.py`, use no sleeps or wall-clock reads, and never suppress failing examples (7.15). A dedicated strategy mixes in events whose rule-relevant metric is a `bool` or `str` for Properties 15, 22, 23 and 24. No property-based testing is hand-rolled.

Unit, example and integration tests cover what properties should not:

- **Threshold-boundary unit tests** (7.9): for each of the six `BaselineRule`s, assert the exact outcome just below warning, at warning, just below critical, and at critical.
- **Severity-ladder unit tests** (7.11): one per ladder row (one source with a critical alert capped at `WARNING`; two sources without critical gives `HIGH`; two sources with critical gives `CRITICAL`; three sources gives `CRITICAL`).
- **No-scenario-coupling tests** (7.10, 1.4, 3.8): a static source scan asserting that none of the three modules or the `config.py` rule table contains a scenario file name or `scenario_id`, plus a behavioral test that renaming a fixture or changing `scenario_id` values leaves the result unchanged.
- **Window-span unit tests** (7.13): a 60-second span forms one group; a 61-second span forms two.
- **Explanation-wording unit test** (7.14): on a representative multi-source report, no explanation contains "caused" and each contains "correlated" or "probable".
- **Duplicate-conflict unit tests** (7.12): one for `SlidingWindow.add` and one for `correlate_events`, each with two concrete conflicting payloads for the same ID; no exception, first payload kept, `Conflict` listed.
- **Invalid-metric unit tests** (7.16, 7.17): an event with a `bool` or `str` metric makes `detect_drift` raise `ValueError` naming rule_id, metric and event_id. The same event in `correlate_events` yields a report whose `invalid_events` holds that ID with a reason, whose `conflicts` is empty, and whose remaining valid events are still grouped. The invalid event is absent from every result, from `late_events`, and from the source count. A report built only from invalid events has no results. An invalid event repeated in the input appears once.
- **JSON serialisation tests** (7.19, 7.21): build a report containing at least one result, one late event, one conflict and one invalid-event entry. Assert `json.dumps` of `model_dump(mode="json")` succeeds, `model_validate` of the dump equals the original, `window_start`/`window_end` are ISO 8601 strings, `severity` is a string, and `event_ids`, `sources` and `time_deltas` are lists. Property 32 adds the generative version (7.20).
- **Schema introspection unit test** (5.2, 5.9, 5.14): assert via `model_fields` that every collection-typed field on the result models is a `tuple`, that the models are frozen, and that `CorrelationResult` exposes exactly the fields listed in requirement 5.2.
- **Fixture integration tests** (7.1–7.4): load each `scenarios/*.jsonl` through `adapters/replay_adapter.py` and `core/event_normalizer.py`, assert counts of 15, 20 and 15, then run `detect_drift` and `correlate_events`:
  - `normal_runtime.jsonl`: zero `DriftAlert`s and no results.
  - `isolated_anomaly.jsonl`: network alerts only for `isolated-net-03`, every result `WARNING`, no `HIGH` or `CRITICAL` group.
  - `cascading_failure.jsonl`: exactly one `CRITICAL` group with process, network and heartbeat evidence, span at most 60 seconds, and `rule_ids` including at least one rule per event type.
- **CI gate** (6.8): `ruff check .` and `pytest -q` pass with all new tests, enforced by `.github/workflows/ci.yml`.

Property-based testing applies here because the detector, window and correlation engine are pure, in-memory functions with large input spaces and clear universal invariants (round trips, idempotence, permutation invariance). Fixture reads and the UI export are covered by the example-based tests above.
