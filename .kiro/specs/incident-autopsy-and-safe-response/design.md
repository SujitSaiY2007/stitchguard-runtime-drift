# Design Document

## Overview

This design completes StitchGuard from correlation output to an operator console. The input is the `CorrelationReport` from `correlate_events` (drift-and-correlation-engine design, section 4). Nothing in that feature changes.

New and replaced modules, in build order:

| Order | Module | Role |
|---|---|---|
| 1 | `core/incident_builder.py` | `CorrelationReport` + events → `IncidentRecord`s (HIGH, CRITICAL) and `IsolatedFinding`s (WARNING) |
| 2 | `core/policy_engine.py` | Policy rule table, recommendations, approval decisions, in-memory simulation |
| 3 | `database/storage.py`, `config.py` | SQLite audit store and its configurable path |
| 4 | `core/pipeline.py` | `run_scenario(path) -> PipelineResult`, replay frames, incident export |
| 5 | `app.py`, `ui/*.py` | "Autopsy" Streamlit command center |
| 6 | `mcp_server/stitchguard_mcp.py`, `.kiro/settings/mcp.json` | Read-only FastMCP server (droppable) |

`core/event_schema.py` stays unchanged. `CorrelatedIncident` already has `incident_id`, `title`, `severity`, `status`, `start_time`, `end_time`, the three entity keys, `evidence_event_ids` (at least two), `alert_ids`, `correlation_window_seconds`, `explanation` and `causal_status="unproven"`. `ContainmentAction` already has `mode="simulation"`, the proposed → approved/rejected → simulated statuses, and a scalar `audit_details` mapping that can carry the action target. Richer evidence (shared keys, deltas, rule IDs) travels in wrapper models next to the incident instead of inside it.

### Design decisions at a glance

| Decision | Choice | Alternatives considered | Rationale |
|---|---|---|---|
| Where evidence detail lives | `IncidentRecord` wraps `CorrelatedIncident` with its `CorrelationResult`, alerts, sequence steps and cross-lane links | Add fields to `CorrelatedIncident` | Keeps the schema unchanged and lets storage persist the plain contract |
| `incident_id` | `INC-{first_event_id}-{YYYYMMDDTHHMMSSZ}` | Hash of `group_id` | Readable in the UI and audit log. Unique because every event belongs to one group |
| Entity keys on an incident | `host_id` is the shared host. `service_id` is the Dominant_Service (most evidence events, alphabetical on ties). `process_id` is the Dominant_Process within that service, by the same rule. The explanation lists every distinct service and process with its count when there is more than one | First evidence event's keys; comma-joined values | `CorrelatedIncident` needs one non-empty value each. The service with the most evidence is the most useful policy target. Choosing the process inside that service keeps the pair consistent |
| Isolated-signal wording | Fixed Isolated_Signal_Text naming the source count, the source and the missing lanes. The correlation engine's explanations are not copied | Reuse the engine's explanations | Those sentences say "These events are correlated", which overstates a single-source signal |
| Simulator location | Inside `core/policy_engine.py` | Separate `core/simulator.py` | `architecture.md` assigns "recommend and simulate" to `policy_engine.py`. The AST scan target list is a tuple, so a future split only adds a path |
| Import guard | Allowlist of imports for the policy module, plus a call denylist | Denylist only | An allowlist cannot miss a host module that nobody thought to list |
| Timestamps | `created_at` = incident `end_time` and `executed_at` = Replay_Time (both event time). Wall-clock decision time goes only into `audit_details["approval_decided_at"]` | Wall clock everywhere | Keeps `PipelineResult` deterministic and guarantees `executed_at >= created_at` (the model rejects the reverse) even when the fixture date is after the real date |
| Approval flow | Two pure steps, `decide` then `simulate`, plus `approve_and_simulate` | Single function with a `confirmed` flag (the current stub) | Matches the proposed → approved → simulated state machine in `security.md` and makes rejection auditable (SG-06.6) |
| Replay controls | Step, Reveal all, Reset, plus an Auto-play toggle. Auto-play is a UI-layer `st.fragment(run_every=0.6)` that calls the same pure `next_cursor("step", ...)` until the end | Timers in the pipeline; Play as a single "jump to end" button | The timer only decides when a step happens, never what a step reveals. Frames stay identical to manual stepping. `architecture.md` is updated to allow timers in the UI layer only |
| Reveal rule | A suture appears as soon as both of its events are revealed. An incident or finding card appears once all its evidence events are revealed | Show sutures only with the card; re-correlate the revealed prefix | Live stitching during playback, from one deterministic full analysis. The frame only filters it, so the UI never runs correlation |
| UI → core boundary | Analysis through `run_scenario` only. Playbook buttons call the policy engine's decision functions and storage | Route everything through the pipeline | `architecture.md` lets UI modules call domain services and storage. Recommendation and detection stay out of the UI |
| Reject button | Included | Approve only | SG-06.6 requires a denied action to stay in the audit history |
| MCP launch | `python -m mcp_server.stitchguard_mcp` from the workspace root. The module also finds the repo root from `__file__`, so it starts by absolute path from any directory | `cwd` or `${workspaceFolder}` in `mcp.json` | Neither key is documented for Kiro. The bootstrap makes the user-config fallback with an absolute path work without code changes |
| MCP scope | Read-only analysis tools. No approval or simulation tool | Expose approve/simulate | `product.md` requires simulated actions to need an explicit user interaction in the app |

## Architecture

```mermaid
flowchart LR
    F[scenarios/*.jsonl] --> RJ[replay_jsonl]
    RJ --> EV[events + issues]
    EV --> CE[correlate_events]
    EV --> DD[detect_drift per valid event]
    CE --> CR[CorrelationReport]
    CR --> IB[build_incidents]
    EV --> IB
    DD --> IB
    IB --> IR[IncidentRecords]
    IB --> FD[IsolatedFindings]
    IR --> RC[recommend_actions]
    RC --> RA[proposed ContainmentActions]
    EV --> ENV[initial SimulatedEnvironment]
    IR --> ENV
    subgraph core/pipeline.py
      RJ
      DD
      CE
      IB
      RC
      ENV
    end
    PR[PipelineResult] --> FR[frame cursor]
    FR --> UI[Autopsy UI]
    UI -- Approve / Reject click --> PE[decide / approve_and_simulate]
    PE --> SR[SimulationRecord]
    UI --> ST[(SQLiteStorage)]
    PR --> MCP[MCP server, read-only]
```

Dependency direction (no cycles, no reverse edges into `ui/`):

```text
app.py ──> ui/* ──> core.pipeline, core.policy_engine (decide, approve_and_simulate), database.storage, config
core.pipeline ──> core.replay_engine, core.baseline_detector, core.correlation_engine,
                  core.incident_builder, core.policy_engine, config
core.incident_builder ──> core.correlation_engine (models), core.event_schema
core.policy_engine ──> core.event_schema, pydantic, stdlib (allowlist)
database.storage ──> core.event_schema, sqlite3, json, threading, pathlib
mcp_server.stitchguard_mcp ──> mcp, core.pipeline, config
```

`core.pipeline` is the only core module that touches a file (through the existing `replay_jsonl`). It does not import Streamlit, Plotly or storage.

## Components and Interfaces

### 1. `core/incident_builder.py`

The stub `build_incidents(groups, alerts, *, window_seconds)` has no callers and raises `NotImplementedError`. It is replaced:

```python
FORBIDDEN_WORDING: re.Pattern[str]  # r"\b(caus(e|ed|es|ing)|root\s+cause)\b", IGNORECASE
CORRELATED_NOT_PROVEN = "correlated, not proven"
ISOLATED_LABEL = "isolated signal, not escalated"

def build_incidents(
    report: CorrelationReport,
    events: Sequence[NormalizedEvent],
    alerts: Sequence[DriftAlert] = (),
) -> IncidentBuildResult: ...

def contains_forbidden_wording(text: str) -> bool: ...
```

`alerts` supplies the `DriftAlert` objects behind `alert_ids`. Alert IDs with no matching object are kept in `alert_ids` and left out of `IncidentRecord.alerts`. `correlate_events` guarantees they exist when the pipeline calls the builder.

Algorithm for each `CorrelationResult` in `report.results` (already sorted):

1. Look up each member event by ID. The lookup keeps the first occurrence of an ID, which matches the correlation engine's de-duplication, so input order never matters. A missing ID raises `ValueError(f"group {group_id}: evidence event {event_id} not in supplied events")` for HIGH/CRITICAL (1.11).
2. `first = events[event_ids[0]]`. `stamp = window_start.strftime("%Y%m%dT%H%M%SZ")`.
3. Sequence steps: group members by `event_type`. For each type take its first member by `(timestamp, event_id)`. Sort types by that first timestamp, then by the fixed lane order process, network, heartbeat for ties. `offset_seconds` is the difference from the previous step (0.0 for the first).
4. Cross-lane links: every `TimeDelta` in `result.time_deltas` whose two events have different `event_type`, kept in the result's order and tagged with `result.group_id`.
5. Severity WARNING → `IsolatedFinding` (step 7). HIGH/CRITICAL → `CorrelatedIncident` (step 6). `INFO` never occurs in a result. If it does, the builder raises `ValueError` naming the group.
6. Incident fields:
   - `incident_id = f"INC-{first.event_id}-{stamp}"`
   - `title = f"Correlated {severity.value} drift on {service_id} across {n} sources"`, using the Dominant_Service below.
   - `severity`, `start_time`, `end_time`, `correlation_window_seconds` from the result. `window_seconds > 300` raises `ValueError` naming the group (1.12). The value is never clamped.
   - `host_id` = the shared host.
   - `service_id` = `_dominant(member.service_id for member in members)` and `process_id` = `_dominant(member.process_id for member in members if member.service_id == service_id)`. `_dominant` counts the values and returns `min(counts, key=lambda v: (-counts[v], v))`, so the highest count wins and ties go to the alphabetically first value.
   - `evidence_event_ids = list(result.event_ids)` and `alert_ids = list(result.alert_ids)`. Fewer than 2 IDs raises `ValueError` before model construction (1.12).
   - `explanation` = `"Probable sequence (correlated, not proven): " + "; then ".join(step texts) + "."`, then an entity sentence when members span several services or processes, then the result's `explanations` joined with spaces. The entity sentence reads, for example, `"Evidence spans 2 services: checkout-worker (5 events), payments-api (2 events); incident keyed to checkout-worker."`, with the same form for processes. Values are listed by count descending, then alphabetically.

   Example for `cascading_failure.jsonl`:

   > Probable sequence (correlated, not proven): process drift first observed at 2026-12-01T10:00:00Z (cascade-proc-01); then network drift at 2026-12-01T10:00:17Z (cascade-net-01, +17.0 s); then heartbeat drift at 2026-12-01T10:00:34Z (cascade-hb-01, +17.0 s). These events are correlated because they share host_id=stitchguard-host-01 and process_entity=pid-2048 and service_id=checkout-worker. …

   The ID is `INC-cascade-proc-01-20261201T100000Z`.
7. Finding fields: `finding_id = f"FND-{first.event_id}-{stamp}"`, `label = ISOLATED_LABEL`, the result's IDs, keys, rules and window, the event types, the cross-lane links, and `explanation = isolated_signal_text(result.sources, event_types)`:

   ```python
   LANE_ORDER = (EventType.PROCESS, EventType.NETWORK, EventType.HEARTBEAT)

   def isolated_signal_text(sources: Sequence[str], present: Iterable[EventType]) -> str:
       missing = [t.value for t in LANE_ORDER if t not in set(present)]
       noun = "source" if len(sources) == 1 else "sources"
       head = f"Isolated signal: {len(sources)} {noun} ({', '.join(sources)}), "
       if missing:
           return head + f"no corroborating {' or '.join(missing)} evidence. Not escalated."
       return head + "no corroborating evidence from another source. Not escalated."
   ```

   For `isolated_anomaly.jsonl` this gives exactly "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat evidence. Not escalated." The result's `explanations` ("These events are correlated because …") are deliberately not copied. `IsolatedFinding` has no field for them, so neither the UI nor the MCP output can show them for a finding.
8. All text comes from fixed templates whose static parts contain no Forbidden_Wording, and the finding template does not contain "correlated". Identifiers are interpolated, so a guard calls `contains_forbidden_wording` on the final title and explanation, and for findings also checks that "correlated" is absent (case-insensitive). If an identifier would introduce a match (for example a service named `cause-svc` or a source named `correlated-feed`), the builder raises `ValueError` naming the group. A reworded explanation would hide the identifier, so the builder refuses it instead. The property test covers the templates with generated identifiers drawn from a safe alphabet.
9. Sort incidents by `(start_time, incident_id)` and findings by `(window_start, finding_id)`.

The builder is pure: no clock, no I/O, no module-level mutable state.

### 2. `core/policy_engine.py`

The stubs `recommend_containment` and `simulate_containment(action, *, actor, confirmed, executed_at)` have no callers and are replaced.

```python
class ServiceState(StrEnum): HEALTHY = "healthy"; DEGRADED = "degraded"; ISOLATED = "isolated"

@dataclass(frozen=True)
class PolicyRule:
    rule_id: str
    severities: frozenset[Severity]
    required_event_types: frozenset[EventType]
    action_type: ActionType
    rationale: str
    def __post_init__(self) -> None: ...   # ValueError naming rule for empty id/severities/rationale

DEFAULT_POLICY_RULES: tuple[PolicyRule, ...]  # PR-PRESERVE-EVIDENCE, PR-PAUSE-INGESTION, PR-ISOLATE-SERVICE
POLICY_ACTOR = "stitchguard-policy"
SIMULATION_PREFIX = "SIMULATION ONLY: "

class ApprovalRequiredError(Exception): ...          # simulate without approved status
class InvalidTransitionError(ValueError): ...       # decision on a non-proposed action

def recommend_actions(
    incident: CorrelatedIncident,
    evidence_types: Iterable[EventType],
    *,
    rules: tuple[PolicyRule, ...] = DEFAULT_POLICY_RULES,
) -> tuple[ContainmentAction, ...]: ...

def initial_environment(
    events: Sequence[NormalizedEvent], incidents: Sequence[CorrelatedIncident]
) -> SimulatedEnvironment: ...

def decide(action: ContainmentAction, decision: ApprovalDecision) -> ContainmentAction: ...
def simulate(
    action: ContainmentAction, environment: SimulatedEnvironment, *, executed_at: datetime
) -> SimulationRecord: ...
def approve_and_simulate(
    action: ContainmentAction,
    environment: SimulatedEnvironment,
    decision: ApprovalDecision,
    *,
    executed_at: datetime,
) -> tuple[ContainmentAction, SimulationRecord]: ...   # (approved action, record)
```

`PolicyRule` is a frozen dataclass like `BaselineRule`, because it is internal configuration and not an exchanged contract. It lives here and not in `config.py`: `config.py` would have to import `core.event_schema` for `Severity` and `ActionType`, and the policy module would then need `config` in its import allowlist.

**Recommendation** (Requirement 3): iterate `rules` in order. A rule matches when `incident.severity in rule.severities` and `rule.required_event_types <= set(evidence_types)`. Only the first match per `ActionType` is kept. Each action:

```python
ContainmentAction(
    action_id=f"ACT-{incident.incident_id}-{rule.action_type.value}",
    incident_id=incident.incident_id,
    action_type=rule.action_type,
    status=ActionStatus.PROPOSED,
    created_at=incident.end_time,
    requested_by=POLICY_ACTOR,
    rationale=rule.rationale,
    audit_details={
        "policy_rule_id": rule.rule_id,
        "target_host_id": incident.host_id,
        "target_service_id": incident.service_id,
        "evidence_count": len(incident.evidence_event_ids),
        "simulation_only": True,
    },
)
```

| Incident | Evidence types | Actions |
|---|---|---|
| CRITICAL | process, network, heartbeat | preserve_evidence, pause_ingestion, isolate_service |
| CRITICAL | process, heartbeat | preserve_evidence, isolate_service |
| HIGH | network + one other | preserve_evidence, pause_ingestion |
| HIGH | no network | preserve_evidence |

Findings never reach `recommend_actions` (2.7).

**State machine** (Requirement 4):

```mermaid
stateDiagram-v2
    [*] --> proposed: recommend_actions
    proposed --> approved: decide(approved=True)
    proposed --> rejected: decide(approved=False)
    approved --> simulated: simulate
    rejected --> [*]
    simulated --> [*]
```

- `decide` raises `InvalidTransitionError(f"action {id} is {status}, expected proposed")` for any status other than `proposed`. It returns `action.model_copy(update=...)` re-validated through `ContainmentAction.model_validate`, with `status` and `audit_details` extended by `approved_by` or `rejected_by` and `approval_decided_at` (ISO 8601 string of `decision.decided_at`).
- `simulate` checks, in order:
  1. `status == approved`, else `ApprovalRequiredError(f"action {id} requires approval (status {status})")`.
  2. `executed_at` is UTC and `>= created_at`.
  3. The target `(target_host_id, target_service_id)` exists in the environment.

  Checks 2 and 3 raise `ValueError` naming the action. The environment value is immutable, so a refused call cannot change it.
- Effects on the target `SimulatedService`:

  | Action | Field changed | Already present when |
  |---|---|---|
  | isolate_service | `state = isolated` | state is `isolated` |
  | pause_ingestion | `ingestion_paused = True` | flag already true |
  | preserve_evidence | `evidence_preserved = True` | flag already true |

- Outcome text: `"SIMULATION ONLY: {service} marked {effect} in the in-app model. No host, process, network or service was changed."` For the already-present case it reads `"... already {effect} in the in-app model; no change recorded. ..."`. A unit test checks that no outcome contains "contained", "terminated", "blocked" or "killed".
- `approve_and_simulate` raises `ApprovalRequiredError` before doing anything when `decision.approved` is false, so a non-approving decision can never produce a simulation. Otherwise it calls `decide` then `simulate`.

**Import allowlist** (Requirement 5): `__future__`, `collections.abc`, `dataclasses`, `datetime`, `enum`, `typing`, `pydantic`, `core.event_schema`. The module calls no `datetime.now()`. Decision time arrives inside `ApprovalDecision`.

### 3. `database/storage.py` and `config.py`

`config.py` additions:

```python
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_PATH = DATA_DIR / "stitchguard_audit.sqlite3"     # ignored by .gitignore (*.sqlite3)
DB_PATH_ENV_VAR = "STITCHGUARD_DB_PATH"

def resolve_db_path(environ: Mapping[str, str] | None = None) -> Path | str:
    """Return ":memory:" or a Path from STITCHGUARD_DB_PATH, else DEFAULT_DB_PATH."""
```

Only this one variable is read. `environ` defaults to `os.environ` at call time, so the AppTest can set it with `monkeypatch.setenv` after `config` is imported.

`SQLiteStorage`:

```python
class StorageError(RuntimeError): ...

@dataclass(frozen=True)
class AuditEntry:
    sequence: int
    action: ContainmentAction
    before_state: Mapping[str, object] | None   # MappingProxyType of JSON-decoded dict
    after_state: Mapping[str, object] | None

class SQLiteStorage:
    def __init__(self, database_path: Path | str) -> None: ...
    def initialize(self) -> None: ...
    def close(self) -> None: ...
    def __enter__(self) -> SQLiteStorage: ...
    def __exit__(self, *exc: object) -> None: ...
    def save_incident(self, incident: CorrelatedIncident) -> None: ...
    def get_incident(self, incident_id: str) -> CorrelatedIncident | None: ...
    def list_incidents(self, *, limit: int = 100) -> list[CorrelatedIncident]: ...
    def record_action(
        self,
        action: ContainmentAction,
        *,
        before_state: Mapping[str, object] | None = None,
        after_state: Mapping[str, object] | None = None,
    ) -> int: ...                                   # returns sequence
    def list_actions(self, *, incident_id: str | None = None) -> list[AuditEntry]: ...
```

`AuditEntry.as_json() -> dict[str, object]` returns `{"sequence", "action" (JSON-mode dump), "before_state", "after_state"}`. The UI passes these dicts to `export_incident`, so the pipeline never imports storage.

Storage takes the before and after state as JSON-safe mappings (the UI passes `record.before.model_dump(mode="json")`). It therefore imports only `core.event_schema` and does not depend on `core.policy_engine`.

Schema (version 1, set with `PRAGMA user_version`):

```sql
CREATE TABLE IF NOT EXISTS incidents (
    incident_id   TEXT PRIMARY KEY,
    severity      TEXT NOT NULL,
    start_time    TEXT NOT NULL,
    end_time      TEXT NOT NULL,
    payload_json  TEXT NOT NULL,
    saved_seq     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS actions (
    seq               INTEGER PRIMARY KEY AUTOINCREMENT,
    action_id         TEXT NOT NULL,
    incident_id       TEXT NOT NULL REFERENCES incidents(incident_id),
    action_type       TEXT NOT NULL,
    status            TEXT NOT NULL,
    mode              TEXT NOT NULL CHECK (mode = 'simulation'),
    created_at        TEXT NOT NULL,
    executed_at       TEXT,
    payload_json      TEXT NOT NULL,
    before_state_json TEXT,
    after_state_json  TEXT
);
CREATE INDEX IF NOT EXISTS actions_by_incident ON actions(incident_id, seq);
```

- One connection per instance, opened in `initialize` with `check_same_thread=False`. A `threading.Lock` guards every operation because Streamlit reruns can run on different threads. `:memory:` therefore keeps one database for the instance's lifetime. `PRAGMA foreign_keys = ON` is set per connection.
- `save_incident`: `INSERT ... ON CONFLICT(incident_id) DO UPDATE SET severity=excluded.severity, ..., payload_json=excluded.payload_json, saved_seq=excluded.saved_seq`. `saved_seq` is `COALESCE(MAX(saved_seq), 0) + 1`, so `list_incidents` orders by `saved_seq DESC` without reading the clock.
- Payloads are written with `model_dump_json()` and read with `model_validate_json()`. Round-trip equality holds because every field is a value type and timestamps are UTC (the same argument as Property 33 of the engine design).
- `sqlite3.IntegrityError` from the foreign key becomes `StorageError(f"incident {incident_id} is not stored; save it before recording actions")`. Any call before `initialize` raises `StorageError("call initialize() first")`. Every query uses `?` placeholders.

### 4. `core/pipeline.py`

```python
@dataclass(frozen=True)
class ReplayFrame:
    cursor: int
    total: int
    events: tuple[NormalizedEvent, ...]
    alerts: tuple[DriftAlert, ...]
    incidents: tuple[IncidentRecord, ...]
    findings: tuple[IsolatedFinding, ...]
    sutures: tuple[CrossLaneLink, ...]                # both endpoints revealed; record may be incomplete
    replay_time: datetime | None
    def alert_level(self, event_id: str) -> Literal["none", "warning", "critical"]: ...
    @property
    def sources(self) -> tuple[EventType, ...]: ...   # distinct revealed event types, lane order

@dataclass(frozen=True)
class PipelineResult:
    source_name: str
    events: tuple[NormalizedEvent, ...]
    issues: tuple[ReplayIssue, ...]
    records_seen: int
    alerts: tuple[DriftAlert, ...]
    report: CorrelationReport
    incidents: tuple[IncidentRecord, ...]
    findings: tuple[IsolatedFinding, ...]
    recommendations: tuple[ContainmentAction, ...]
    initial_environment: SimulatedEnvironment
    def frame(self, cursor: int) -> ReplayFrame: ...
    def incident(self, incident_id: str) -> IncidentRecord: ...            # LookupError naming ID
    def recommendations_for(self, incident_id: str) -> tuple[ContainmentAction, ...]: ...

def run_scenario(path: Path, *, window_seconds: int = CORRELATION_WINDOW_SECONDS) -> PipelineResult: ...
def export_incident(
    result: PipelineResult, incident_id: str, audit: Sequence[Mapping[str, object]] = ()
) -> str: ...                                     # audit items are AuditEntry.as_json() dicts
```

`run_scenario` steps:

1. `replay = replay_jsonl(path)`. A missing file yields a file-level issue and no events (7.3).
2. `report = correlate_events(replay.events, window_seconds=window_seconds)`. The engine de-duplicates events and records invalid ones.
3. `alerts`: for each first-seen event whose ID is not in `report.invalid_events`, call `detect_drift(event)`. The result is sorted by `(created_at, alert_id)`. Property 24 of the engine design guarantees these are the alerts the engine used.
4. `built = build_incidents(report, replay.events, alerts)`.
5. `recommendations`: for each incident record, `recommend_actions(record.incident, record.event_types)`, concatenated in incident order.
6. `initial_environment(replay.events, [r.incident for r in built.incidents])`.

`frame(cursor)` clamps the cursor to `0..len(events)`, takes `events[:cursor]` in file order and builds `revealed = {event_id}`. It keeps the alerts whose `event_ids ⊆ revealed`, and the incidents and findings whose `event_ids ⊆ revealed`. `replay_time` is the maximum revealed timestamp, or `None` at cursor 0. An incident appears only after all its evidence is revealed. Its `end_time` is then at most `replay_time`, which is why `replay_time` is a valid `executed_at`.

`sutures` is computed independently of record completeness. The frame walks the `cross_lane_links` of every incident record and finding in `PipelineResult` (not only the revealed ones), keeps each link whose `earlier_event_id` and `later_event_id` are both in `revealed`, and sorts the kept links by the later event's `(timestamp, event_id)`. A link always joins two events of the same Correlation_Result, so a partially revealed group can show sutures but never a suture to another group. For `cascading_failure.jsonl`, whose file order is the six process events, then the seven network events, then the seven heartbeat events:

| Cursor | Last revealed | Sutures | Incident card |
|---|---|---|---|
| 6 | `cascade-proc-06` | 0 | no |
| 7 | `cascade-net-01` | 1 (`proc-06 → net-01`, +5.0 s) | no |
| 14 | `cascade-hb-01` | 2 (adds `net-07 → hb-01`, +4.0 s) | no |
| 20 | `cascade-hb-07` | 2 | yes |

`export_incident` returns `json.dumps(payload, indent=2, sort_keys=True)` where `payload` holds `note: "correlated, not proven"`, `simulation_only: true`, `incident`, `correlation`, `evidence_events` (evidence order), `alerts`, `recommendations` and `audit_history` (the supplied `AuditEntry.as_json()` dicts in order). Every value comes from `model_dump(mode="json")`. The function reads no clock, so equal inputs give byte-identical output.

Pipeline acceptance on the fixtures (verified against the current engine):

| Scenario | Events | Alerts | Incidents | Findings | Recommendations |
|---|---|---|---|---|---|
| normal_runtime | 15 | 0 | 0 | 0 | 0 |
| cascading_failure | 20 | 40 | 1 CRITICAL, `INC-cascade-proc-01-20261201T100000Z`, 20 evidence IDs, window 10:00:00Z–10:00:49Z | 0 | 3 |
| isolated_anomaly | 15 | ≥1, all on `isolated-net-03` | 0 | 1 WARNING `("isolated-net-03",)` | 0 |

### 5. Autopsy UI

The `ui/` modules no longer hold unimplemented stubs. All of them render domain values only.

| Module | Public functions | Content |
|---|---|---|
| `ui/theme.py` (new) | `inject_css()`, `SEVERITY_COLOURS`, `badge_html(label, level)` | Scoped CSS for `.sg-*` classes, hard offset shadows, 2px borders, monospace for IDs |
| `ui/replay_controls.py` (new) | `next_cursor(command, cursor, total) -> int`, `autoplay_tick(cursor, total)`, `ensure_state(scenario, result)`, `render_replay_controls(result)` | Session-state cursor, Step / Reveal all / Reset, Auto-play fragment |
| `ui/dashboard.py` | `render_header(...)`, `render_kpis(frame)`, `render_event_stream(frame)` | Header, KPI row, live event stream |
| `ui/incident_timeline.py` | `build_autopsy_figure(frame) -> go.Figure`, `render_autopsy_timeline(frame)` | Three-lane Plotly timeline with sutures |
| `ui/evidence_panel.py` | `render_evidence_panel(frame) -> IncidentRecord \| None` | Incident selector and evidence, isolated card, or no-incident card |
| `ui/playbook_panel.py` | `render_playbook(result, record, storage, *, clock)` | Recommendations, approve/reject, before/after, audit table, export |
| `app.py` | `render_page()`, plus the existing `load_scenario` and `workspace_readiness` | Composition, cached `run_scenario`, cached storage, tabs |

**Layout.**

```text
┌ STITCHGUARD · REPLAY · [scenario ▾] · process ● network ● heartbeat ● · SIMULATION ONLY ┐
│ [⏭ Step] [⏩ Reveal all] [⟲ Reset] (◯ Auto-play)   event 20 of 20 · replay 10:00:49Z      │
├ KPI: EVENTS · SOURCES · ACTIVE ALERTS · INCIDENTS · ISOLATED SIGNALS ───────────────────┤
│ Tabs: [Autopsy] [Event records] [Data quality]                                           │
│ ┌ Event stream (3) ┐┌ Autopsy timeline (6) ────────────────┐┌ Evidence (3) ───────────┐  │
│ │ newest first     ││ process   ●●●●●●                      ││ CRITICAL  INC-…         │  │
│ │ src · ts · ids   ││ network          ╲Δt +5.0 s ●●●●●●●   ││ shared keys, rules,     │  │
│ │ metrics · badge  ││ heartbeat               ╲Δt +4.0 s ●●●││ Δt links, alerts        │  │
│ └──────────────────┘└───────────────────────────────────────┘│ CORRELATED, NOT PROVEN  │  │
│ ┌ Playbook · SIMULATION ONLY ─────────────────────────────────────────────────────────┐ │
│ │ actions + [Approve and simulate] [Reject] · before/after · audit history · export  │ │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

Column ratios are `[3, 6, 3]`. Panels are `st.container(border=True)` wrapped in `.sg-panel` markup.

**Session state** (keys prefixed `sg_`):

| Key | Value | Reset when |
|---|---|---|
| `sg_scenario` | selectbox value | n/a |
| `sg_loaded_scenario` | scenario the state below belongs to | scenario changes |
| `sg_cursor` | int | scenario changes (set to `len(events)`), Reset (0), Step and Auto-play ticks (+1), Reveal all (`len(events)`) |
| `sg_autoplay` | Auto-play toggle value (widget key) | set to `False` on scenario change, Reset, Reveal all and when the end is reached |
| `sg_autoplay_stop` | `bool` request to turn Auto-play off on the next run | consumed at the top of the next run |
| `sg_page_run`, `sg_ticker_seen_run` | full-run counter, and the counter value the ticker last saw | never (monotonic) |
| `sg_environment` | `SimulatedEnvironment` | scenario changes (set to `initial_environment`) |
| `sg_action_status` | `dict[action_id, ActionStatus]` | scenario changes |
| `sg_last_simulation` | `SimulationRecord \| None` | scenario changes |
| `sg_operator` | operator text input (default `local-operator`) | never |

**Replay controls (`ui/replay_controls.py`).**

```python
ReplayCommand = Literal["step", "reveal_all", "reset"]
AUTOPLAY_INTERVAL_SECONDS = 0.6

def next_cursor(command: ReplayCommand, cursor: int, total: int) -> int: ...
    # step → min(cursor + 1, total); reveal_all → total; reset → 0. The Step_Function.

def autoplay_tick(cursor: int, total: int) -> tuple[int, bool]: ...
    # (next_cursor("step", cursor, total), keep_running). keep_running is False once the result == total.
```

- Step, Reveal all and Reset are `st.button`s with `on_click` callbacks that call `next_cursor`. Reset and Reveal all also set `sg_autoplay = False`. Callbacks run before the script body, so writing a widget key there is allowed.
- Auto-play is `st.toggle("Auto-play", key="sg_autoplay")`, disabled when `cursor == total`.
- The ticker is a fragment created on each run. Its interval depends on the toggle:

  ```python
  def _ticker() -> None:
      cursor, keep = autoplay_tick(st.session_state.sg_cursor, total)
      st.session_state.sg_cursor = cursor
      if not keep:
          st.session_state.sg_autoplay_stop = True
      st.rerun()                     # scope="app": KPI, stream, timeline and evidence refresh

  if st.session_state.get("sg_autoplay"):
      st.fragment(run_every=AUTOPLAY_INTERVAL_SECONDS)(_ticker)()
  ```

  Streamlit also calls a fragment once during every full run. If that call ticked, each `st.rerun()` would tick again at once and skip the interval. So the ticker only ticks on timer reruns. `app.py` increments `sg_page_run` at the top of every full run. A fragment-only rerun does not execute that line. `_ticker` compares `sg_page_run` with the value it saw last (`sg_ticker_seen_run`). If they differ, this is the in-run call: it records the value and returns without ticking. If they are equal, this is a timer rerun, and it ticks.
- A widget's key cannot be written after the widget renders in the same run. So the end-of-play stop goes through `sg_autoplay_stop`, which `ensure_state` turns into `sg_autoplay = False` at the top of the next run, before the toggle renders.
- Each tick only calls `next_cursor("step", ...)`, so the frames shown during Auto-play are the frames that repeated Step clicks show (8.7). The 0.6 s interval affects only when a step happens. `core/`, `adapters/` and `database/` stay timer-free (8.9).
- `.kiro/steering/architecture.md`, "Design constraints": the line "No hidden background threads or nondeterministic timers in the deterministic replay path." becomes "No background threads or timers in `core/`, `adapters/` or `database/`. A UI-layer timer (for example `st.fragment(run_every=...)`) is allowed only to trigger the same deterministic step function a user can press. It must never change what a step reveals."

Disabled states follow 8.5.

**Caching.** `@st.cache_data(show_spinner=False)` wraps `run_scenario` keyed by the path string. `@st.cache_resource` wraps `SQLiteStorage(resolve_db_path())` plus `initialize()`, keyed by the resolved path string. All pipeline outputs are frozen, so sharing is safe.

**Header source status.** Each of process, network and heartbeat shows "●" with a text label: "ACTIVE" when the scenario has events of that type, "NO DATA" otherwise, and "DEGRADED" when the replay has issues.

**KPI row.** The row uses `frame.events`, `frame.sources`, `frame.alerts`, `frame.incidents` and `frame.findings`. Metric cards use the existing green-shadow styling.

**Event stream.** Revealed events are listed newest first in an `st.container(height=520)`. Each row shows an `sg-stream-row` with a source tag, the UTC timestamp in monospace, the event ID, `host/service/process`, `metrics` as `k=v` pairs and an alert badge from `frame.alert_level(event_id)` with text (`OK`, `WARN`, `CRIT`), not colour alone.

**Autopsy timeline (`build_autopsy_figure`).**

- `go.Figure` with a categorical y-axis whose `categoryarray = ["heartbeat", "network", "process"]` (process is drawn on top). All three lanes are present even when empty, through an invisible anchor trace.
- The x-axis is UTC timestamp, titled "Event time (UTC)". The y-axis is titled "Signal source (lane)".
- One scatter trace per alert level, so the legend names "No alert", "Warning alert" and "Critical alert":

  | Level | Colour | Symbol |
  |---|---|---|
  | none | `#00FF66` | circle |
  | warning | `#FFB020` | diamond |
  | critical | `#FF3B4F` | x |

  Hover shows the event ID, UTC timestamp, host, service and process, measurements and alert IDs.
- Sutures: one `go.Scatter(mode="lines", line=dict(dash="dash", width=2, color="#FFFFFF"))` per link in `frame.sutures`, from (earlier ts, earlier lane) to (later ts, later lane). A text annotation at the midpoint reads `Δt +{delta:.1f} s`, and the hover names the `group_id`. The UI does not decide which links to draw. `frame.sutures` already holds exactly the links whose two events are revealed, so stitches appear live during playback while the incident card waits for the full evidence (9.3). Links come only from builder output, so no suture can join events of different results (9.4). For the cascade, `cascade-proc-06 → cascade-net-01` (+5.0 s) appears at cursor 7 and `cascade-net-07 → cascade-hb-01` (+4.0 s) at cursor 14.
- Layout: `plotly_dark` template, `paper_bgcolor`/`plot_bgcolor` `#14141C`. The caption under the chart is "Sutures show correlated evidence, not proven causation."
- With an empty frame, `render_autopsy_timeline` shows `st.info("Press Step, Reveal all or Auto-play to reveal events.")` instead of a chart.

**Evidence panel.**

- With incidents: `st.selectbox("Incident", [r.incident.incident_id ...], key="sg_incident")`. The panel shows the severity badge (`CRITICAL` text on `#FF3B4F`, `HIGH` on `#FF6B35`), title, window and `correlation_window_seconds`, shared keys as monospace `key=value` chips, rule IDs, the `explanations` list, cross-lane links as `earlier → later · Δt +S s`, and an alert dataframe (alert ID, rule, observed, baseline, severity). It ends with the `sg-note` box "CORRELATED, NOT PROVEN: shared keys and timing show a candidate relationship, not proof of origin."
- Findings only: an amber `.sg-card-amber` "ISOLATED SIGNAL, NOT ESCALATED" with the finding ID, event IDs, rule IDs and the finding's Isolated_Signal_Text. The card shows neither the correlation engine's explanations nor the "CORRELATED, NOT PROVEN" note (10.3).
- Neither: a green `.sg-card-green` "No correlated incident · event N of M revealed".

**Playbook panel.** It is shown below the three columns when an incident is selected. Otherwise it shows "No containment recommended" (with "isolated signal, not escalated" when findings exist).

- Each recommendation card shows the action type, `policy_rule_id`, rationale, a `SIMULATION ONLY` tag and the session status.
- `if st.button("Approve and simulate", key=f"approve-{action_id}")`:
  1. `decision = ApprovalDecision(actor=operator, approved=True, decided_at=clock())`.
  2. `approved, record = approve_and_simulate(action, env, decision, executed_at=frame.replay_time)`.
  3. `storage.save_incident(incident)`, then `record_action(approved)`, then `record_action(record.action, before_state=..., after_state=...)`.
  4. Only after all three succeed, update `sg_environment`, `sg_action_status` and `sg_last_simulation`, then call `st.rerun()`.
- "Reject" does the same with `approved=False` through `decide`, records the rejected action, and leaves the environment unchanged.
- `StorageError`, `ApprovalRequiredError` and `ValueError` are caught around this block, shown with `st.error`, and session state is not updated (11.10).
- Before/after table: target service `state`, `ingestion_paused` and `evidence_preserved`, as columns "Before" and "After (simulated)".
- Audit history: `storage.list_actions(incident_id=...)` as a dataframe with sequence, action ID, type, status, actor (`approved_by`/`rejected_by`/`requested_by`), `executed_at` and outcome.
- `st.download_button("Export incident JSON", export_incident(result, id, audit), file_name=f"{id}.json", mime="application/json")`.

**Tabs.** "Autopsy" is new. "Event records" keeps the existing table, filter and normalized export. "Data quality" keeps the existing replay quality report and adds three tables: late events, conflicts and invalid events from `result.report`. The Kiro readiness expander and footer remain, with the footer text updated to drop "pre-Kiro". `app.load_scenario` and `app.workspace_readiness` keep their signatures for `tests/test_app_smoke.py`.

### 6. MCP server (droppable)

```python
mcp = FastMCP("stitchguard")

@mcp.tool()
def list_scenarios() -> list[dict[str, str]]: ...
@mcp.tool()
def analyze_scenario(scenario: str) -> dict[str, object]: ...
@mcp.tool()
def get_incident(scenario: str, incident_id: str) -> dict[str, object]: ...
@mcp.tool()
def explain_link(scenario: str, earlier_event_id: str, later_event_id: str) -> dict[str, object]: ...

if __name__ == "__main__":
    mcp.run()          # stdio transport
```

**Launching from any working directory.** The module starts with a bootstrap, before any project import:

```python
import sys
from pathlib import Path

def ensure_repo_on_path(sys_path: list[str], module_file: Path) -> Path:
    """Insert the repository root (parent of mcp_server/) at sys_path[0] if it is missing."""
    root = module_file.resolve().parents[1]
    if str(root) not in sys_path:
        sys_path.insert(0, str(root))
    return root

REPO_ROOT = ensure_repo_on_path(sys.path, Path(__file__))

from mcp.server.fastmcp import FastMCP          # noqa: E402
from config import SCENARIO_DESCRIPTIONS, SCENARIO_FILES   # noqa: E402
from core.pipeline import export_incident, run_scenario    # noqa: E402
```

- `python -m mcp_server.stitchguard_mcp` from the workspace root already has the root on `sys.path`, so the bootstrap does nothing.
- `python C:/…/mcp_server/stitchguard_mcp.py` from any directory puts `mcp_server/` on `sys.path[0]`. The bootstrap then adds the root, so `config` and `core` import.
- Scenario paths come from `config.SCENARIO_FILES`, which is built from `config.py`'s own `__file__`, so the working directory never matters (12.2).
- `# noqa: E402` is needed because Ruff's `E4` rules are enabled and these imports must follow the bootstrap. The comment is limited to those lines.

Other details:

- `FastMCP.tool()` returns the decorated function unchanged, so tests call the tools directly and check registration with `asyncio.run(mcp.list_tools())`.
- `_resolve(scenario)` matches case-insensitively against `SCENARIO_FILES` keys and their file stems. It raises `ValueError("unknown scenario 'x'; valid: ...")` otherwise. No user string ever becomes a path (12.4).
- `_result(path)` wraps `run_scenario` in `functools.lru_cache(maxsize=8)`. The fixtures are version-controlled, so caching per process is safe.
- `get_incident` returns `json.loads(export_incident(...))`.
- `explain_link` finds the `CorrelationResult` containing both IDs in `result.report.results` and returns `group_id`, `shared_keys` and `delta_seconds = abs(t2 - t1)`. The rest depends on the group severity:
  - HIGH or CRITICAL: `incident_id`, and an explanation of the form "These events are correlated, not proven: both belong to group … and share …".
  - WARNING: `finding_id`, and the finding's Isolated_Signal_Text as the explanation, with no "correlated" wording (12.9).

  If the events are in different results or in none, it returns `linked: false` with the reason. An unknown event ID raises `ValueError`.
- `requirements.txt` gains `mcp>=1.2` (FastMCP's first SDK release) in this task group only. `mcp_server/__init__.py` makes the package importable.
- `.kiro/settings/mcp.json` (new file):

  ```json
  {
    "mcpServers": {
      "stitchguard": {
        "command": "python",
        "args": ["-m", "mcp_server.stitchguard_mcp"],
        "disabled": false,
        "autoApprove": ["list_scenarios", "analyze_scenario", "get_incident", "explain_link"]
      }
    }
  }
  ```

  All four tools are read-only, so auto-approval is low risk. The Kiro docs do not state the working directory used to launch a workspace stdio server, nor whether `cwd` or `${workspaceFolder}` are supported (https://kiro.dev/docs/mcp/configuration.md). The committed entry uses `-m`, which needs the workspace root as working directory. The task includes checking "Kiro - MCP Logs" after registration. If launch fails, the fallback is an entry in the user-level `~/.kiro/settings/mcp.json`, which is not committed: `"args": ["<absolute path>/mcp_server/stitchguard_mcp.py"]`. It works from any working directory because of the `__file__` bootstrap above.

## Data Models

New frozen Pydantic models subclass `DomainModel` from `core/event_schema.py`. Collections are tuples.

```python
# core/incident_builder.py
class SequenceStep(DomainModel):
    event_type: EventType
    first_event_id: Identifier
    first_seen: datetime                                   # UTC
    offset_seconds: float = Field(ge=0, allow_inf_nan=False)

class CrossLaneLink(DomainModel):
    group_id: Identifier                                   # owning CorrelationResult
    earlier_event_id: Identifier
    later_event_id: Identifier
    earlier_type: EventType
    later_type: EventType
    delta_seconds: float = Field(ge=0, allow_inf_nan=False)

class IncidentRecord(DomainModel):
    incident: CorrelatedIncident
    correlation: CorrelationResult
    event_types: tuple[EventType, ...]                     # probable-sequence order
    alerts: tuple[DriftAlert, ...]                         # sorted by alert_id
    sequence: tuple[SequenceStep, ...]
    cross_lane_links: tuple[CrossLaneLink, ...]

class IsolatedFinding(DomainModel):
    finding_id: Identifier
    label: Literal["isolated signal, not escalated"] = "isolated signal, not escalated"
    severity: Literal[Severity.WARNING] = Severity.WARNING
    event_ids: tuple[Identifier, ...]
    alert_ids: tuple[Identifier, ...]
    sources: tuple[Identifier, ...]
    event_types: tuple[EventType, ...]
    shared_keys: tuple[SharedKey, ...]
    rule_ids: tuple[Identifier, ...]
    window_start: datetime
    window_end: datetime
    alerts: tuple[DriftAlert, ...]
    cross_lane_links: tuple[CrossLaneLink, ...]
    explanation: Identifier                                # Isolated_Signal_Text only; no engine explanations

class IncidentBuildResult(DomainModel):
    incidents: tuple[IncidentRecord, ...] = ()
    findings: tuple[IsolatedFinding, ...] = ()

# core/policy_engine.py
class SimulatedService(DomainModel):
    host_id: Identifier
    service_id: Identifier
    state: ServiceState
    ingestion_paused: bool = False
    evidence_preserved: bool = False

class SimulatedEnvironment(DomainModel):
    services: tuple[SimulatedService, ...] = ()            # validator: sorted, unique (host, service)
    def get(self, host_id: str, service_id: str) -> SimulatedService | None: ...
    def with_service(self, service: SimulatedService) -> SimulatedEnvironment: ...

class ApprovalDecision(DomainModel):
    actor: Identifier
    approved: bool
    decided_at: datetime                                   # Processing_Time, UTC-validated

class SimulationRecord(DomainModel):
    action: ContainmentAction                              # status simulated
    before: SimulatedEnvironment
    after: SimulatedEnvironment
```

`CorrelatedIncident` and `ContainmentAction` carry `list` and `dict` fields from the existing schema. Those containers are mutable in place despite `frozen=True`. The builder and policy engine never mutate them after construction, and all transitions go through `model_copy(update=...)` followed by `model_validate`.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system—essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: The host-API scanner has no blind spots and the policy module is clean

For all generated snippets that import or call a Host_API in any supported form (`import m`, `import m as a`, `import m.sub`, `from m import n`, `from m import n as a`, inside a function, class, `if` or `try` body, `__import__("m")`, `importlib.import_module("m")`, and calls to `eval`, `exec`, `compile` or `open`), the scanner reports at least one finding. For all generated snippets that use only allowlisted imports, it reports none. Scanning `core/policy_engine.py` reports none.

**Validates: Requirements 5.1, 5.2, 13.2**

### Property 2: No simulation without approval

For all recommended actions on generated incidents, all Simulated_Environments containing the target, and all action statuses other than `approved`, `simulate` raises `ApprovalRequiredError`. For all non-approving Approval_Decisions, `approve_and_simulate` raises `ApprovalRequiredError`. In both cases the environment equals its value before the call. For all approving decisions, the Simulation_Record's `before` equals the input, its action is `simulated` with `executed_at` set, and `after` differs from `before` in at most the target entry.

**Validates: Requirements 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.12**

### Property 3: Incidents always have multi-event evidence and careful wording

For all bounded generated event sets passed through `correlate_events` and `build_incidents`:

- Every Incident has severity HIGH or CRITICAL and two or more `evidence_event_ids`, equal in order to its Correlation_Result `event_ids`.
- Its title and explanation contain no Forbidden_Wording, and the explanation starts with "Probable sequence (correlated, not proven): ".
- Its `service_id` is the Dominant_Service of its evidence events.
- Every WARNING result yields exactly one Isolated_Finding and no Incident. The finding's explanation equals `isolated_signal_text(sources, event_types)` and contains no "correlated" in any case.
- Building from any permutation of the events yields an equal result.

The event strategy draws services from three values, so multi-service groups and count ties occur.

**Validates: Requirements 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 1.9, 1.14, 2.1, 2.3, 2.5**

### Property 4: Storage round trip

For all generated `CorrelatedIncident` values and `ContainmentAction` values (any status, with `executed_at` when simulated, optional before and after state), saving to an in-memory Storage and reading back returns an equal Incident from `get_incident` and `list_incidents`, and equal actions and states in insertion order from `list_actions`. Recording the same `action_id` twice yields two audit entries.

**Validates: Requirements 6.6, 6.7, 6.8, 6.9**

## Error Handling

| Condition | Where | Behaviour |
|---|---|---|
| HIGH/CRITICAL result references an event not supplied | incident builder | `ValueError` naming event ID and `group_id` |
| HIGH/CRITICAL result with < 2 events, `window_seconds > 300`, or `INFO` severity | incident builder | `ValueError` naming `group_id` |
| Interpolated identifier creates Forbidden_Wording | incident builder | `ValueError` naming `group_id` |
| Invalid `PolicyRule` | policy engine | `ValueError` naming the rule |
| Decision on a non-proposed action | policy engine | `InvalidTransitionError` naming action and status |
| Simulate without `approved` status, or a non-approving decision in `approve_and_simulate` | policy engine | `ApprovalRequiredError`, environment unchanged |
| `executed_at` non-UTC or before `created_at`; target not in environment | policy engine | `ValueError` naming action |
| Storage used before `initialize` | storage | `StorageError("call initialize() first")` |
| Action for an unsaved incident | storage | `StorageError` naming `incident_id` |
| Missing or unreadable scenario | pipeline | `PipelineResult` with a file-level issue and empty outputs |
| Malformed lines, invalid metrics, conflicts, late events | pipeline | Visible in `issues` and `report`, shown in the Data quality tab |
| Unknown `incident_id` lookup | pipeline | `LookupError` naming the ID |
| Storage or policy error during a click | UI | `st.error(...)`, session state unchanged |
| Unknown scenario, incident or event in an MCP tool | MCP server | `ValueError` listing valid names or naming the ID |

## Testing Strategy

All Hypothesis tests use `@settings(max_examples=50)`, bounded strategies, no sleeps, no wall-clock reads and no suppressed health checks. Each carries `# Feature: incident-autopsy-and-safe-response, Property N: <text>`. Event generation reuses `tests/strategies_drift.py`. A new `tests/strategies_autopsy.py` adds incidents, actions, environments and decisions, with identifiers drawn from a lowercase alphabet that cannot form Forbidden_Wording.

**Property tests (one test per property):**

- `tests/test_policy_isolation_properties.py`: Property 1. The scanner lives in `tests/host_api_scan.py`. It walks the AST and reports a non-allowlisted `Import`/`ImportFrom` at any depth, `Name` calls to `__import__`, `eval`, `exec`, `compile`, `open` and `breakpoint`, attribute calls on `importlib`, and any reference to `builtins` or `__builtins__`. The scan target list is `("core/policy_engine.py",)`.
- `tests/test_policy_properties.py`: Property 2.
- `tests/test_incident_properties.py`: Property 3.
- `tests/test_storage_properties.py`: Property 4.

**Unit tests:**

- `tests/test_incident_builder.py`:
  - ID format, evidence order, alert IDs, severity copy, sequence-step order and offsets, and cross-lane links from deltas with `group_id`.
  - Dominant service: a hand-built two-service HIGH result with 3 and 2 events takes the 3-event service. A 2-and-2 tie takes the alphabetically first service. `process_id` comes from the chosen service. The explanation names both services with counts.
  - Every `ValueError` path, including a source or service name that would introduce Forbidden_Wording or "correlated" text.
  - The cascade explanation text, and `contains_forbidden_wording` (flags "caused" and "Root Cause", ignores "because").
- `tests/test_isolated_signal_wording.py`:
  - On `isolated_anomaly.jsonl`, the finding explanation equals "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat evidence. Not escalated." and `"correlated" not in explanation.lower()`.
  - `isolated_signal_text` handles a two-type finding (one missing type) and an all-types finding ("no corroborating evidence from another source").
  - A WARNING finding built from a result whose `explanations` say "These events are correlated" does not contain that sentence.
- `tests/test_policy_engine.py`: rule table contents and order; `PolicyRule` validation; each row of the recommendation table; action field values and `audit_details`; initial environment states; each effect and the already-present case; outcome wording (prefix, no "contained"/"terminated"/"blocked"/"killed"); transitions and errors; `executed_at` checks; no `datetime.now` in the module source.
- `tests/test_storage.py`: `:memory:` and `tmp_path` file paths; idempotent `initialize`; schema version 1; upsert; `list_incidents` order and limit; append-only actions; `incident_id` filter; foreign-key error; use before `initialize`; `mode` CHECK rejects a hand-written non-simulation row; `resolve_db_path` with and without the variable.
- `tests/test_pipeline.py`:
  - The three fixture rows of the acceptance table.
  - The missing-file path, and a fixture copy in `tmp_path` with a malformed line and a `bool` metric.
  - Repeat-run equality.
  - `frame` clamping, the reveal rule and `replay_time`.
  - Progressive sutures: the cascade cursor table above (6 → 0 sutures, 7 → 1, 14 → 2, 20 → 2 plus the incident), and no suture ever joins two `group_id`s.
  - `alert_level`, lookups, and `export_incident` byte-stable output containing the note and audit history.
- `tests/test_ui_pure.py`:
  - `next_cursor` for each command and bound.
  - `autoplay_tick` from 0 to the end equals the sequence of repeated `next_cursor("step", ...)` calls, and reports `keep_running=False` exactly on reaching `total` and on any later call.
  - `build_autopsy_figure` for the cascade at cursor 20: three lanes present, legend names, and exactly two dashed sutures labelled `Δt +5.0 s` and `Δt +4.0 s`.
  - `build_autopsy_figure` for the cascade at cursor 7 (one suture) and for the isolated frame (no sutures).
- `tests/test_ui_boundaries.py`:
  - An AST check that `app.py` and `ui/` import none of `core.baseline_detector`, `core.sliding_window`, `correlate_events`, `build_incidents` or `recommend_actions`, and that `core/pipeline.py` imports no `streamlit`, `plotly` or `database`.
  - A timer check that `core/`, `adapters/` and `database/` import no `time`, `sched` or `asyncio` and call no `sleep`. `threading` is allowed only in `database/storage.py` and only as `threading.Lock`.
  - That UI source text contains no Forbidden_Wording.
- `tests/test_app_autopsy_smoke.py` (Streamlit `AppTest`): `monkeypatch.setenv("STITCHGUARD_DB_PATH", ":memory:")`, then `AppTest.from_file("app.py", default_timeout=60)`. For each scenario, select it by key `sg_scenario` and run. Assert `not at.exception`. Cascade: the markdown contains `INC-cascade-proc-01-20261201T100000Z` and "CORRELATED, NOT PROVEN". Isolated: it contains "ISOLATED SIGNAL, NOT ESCALATED" and no `INC-`. Normal: it contains "No correlated incident".
- `tests/test_policy_safety.py` (existing): `CODE_ROOTS` gains `"mcp_server"` in task group 6.
- `tests/test_mcp_server.py` (group 6):
  - Each tool's output for the fixtures.
  - `explain_link` on two cascade events gives "correlated, not proven". On the isolated finding it gives the Isolated_Signal_Text and no "correlated".
  - Unknown scenario, incident and event errors, and the registered tool names.
  - `ensure_repo_on_path` on a list without the root inserts it at index 0, is idempotent, and returns the directory that holds `config.py`.
  - `runpy.run_path(<absolute path>, run_name="stitchguard_mcp_probe")` with `chdir` to `tmp_path` exposes an `mcp` object with the four tools. Because of `run_name`, it does not start the stdio loop.
  - Read-only behaviour (no `database` import), and no module outside `mcp_server/` imports `mcp`.

**Environment note.** On this machine `plotly` and `mcp` are not installed, so `tests/test_app_smoke.py` currently fails at collection with `ModuleNotFoundError: plotly`. The other 115 tests pass. Both packages are, or will be, in `requirements.txt`, which CI installs. Local runs need `pip install -r requirements.txt`.

**CI.** `ruff check .` and `pytest -q` through the existing workflow. No workflow change is needed.
