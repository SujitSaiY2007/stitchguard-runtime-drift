# Implementation Plan: Incident Autopsy and Safe Response

## Overview

Implementation language is Python, as in the design. Task groups follow the approved order: incident builder, policy simulator, audit storage, pipeline, Autopsy UI, and the droppable MCP server. The input is the `CorrelationReport` from `core/correlation_engine.py`, which is not modified. `core/event_schema.py` is not modified.

**Before task 1.1:** run `pip install -r requirements.txt`. On this machine `plotly` is missing, so `tests/test_app_smoke.py` fails at collection. The `PreTaskExec` quality gate runs `ruff check . && python -m pytest -q` and would stop every task until the package is installed.

The `.kiro/steering/architecture.md` timer rule was already updated during the spec revision. Task 5.1 only confirms the wording.

## Tasks

- [ ] 1. Incident builder in core/incident_builder.py
  - [ ] 1.1 Implement the models, wording helpers and `build_incidents`
    - Replace the stub with `SequenceStep`, `CrossLaneLink` (with `group_id`), `IncidentRecord`, `IsolatedFinding` and `IncidentBuildResult`, all frozen `DomainModel` subclasses with tuple collections
    - Add `FORBIDDEN_WORDING`, `contains_forbidden_wording`, `LANE_ORDER` and `isolated_signal_text`
    - Incident path:
      - `INC-{first_event_id}-{YYYYMMDDTHHMMSSZ}` ID; evidence and alert IDs copied in order; severity, window and `correlation_window_seconds` copied
      - Dominant_Service and Dominant_Process chosen by `(-count, value)`
      - Sequence steps, and cross-lane links tagged with `group_id`
      - Explanation: "Probable sequence (correlated, not proven): …", then the entity sentence with counts when there is more than one service or process, then the engine explanations
    - Finding path: `FND-…` ID and the Isolated_Signal_Text only. Never copy the engine's "These events are correlated …" explanations
    - Raise `ValueError` naming the group for:
      - a missing event
      - fewer than 2 events
      - `window_seconds > 300`
      - `INFO` severity
      - Forbidden_Wording in a title or explanation
      - "correlated" in a finding explanation
    - Sort incidents by `(start_time, incident_id)` and findings by `(window_start, finding_id)`. No clock, no I/O, no module-level mutable state
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 1.11, 1.12, 1.13, 1.14, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_
  - [ ] 1.2 Write unit tests for the incident builder and the isolated-signal wording
    - `tests/test_incident_builder.py`:
      - ID format, evidence order, alert IDs, severity copy, sequence steps and cross-lane links
      - Dominant service (3 vs 2 events takes the larger; 2 vs 2 takes the alphabetically first), with `process_id` from the chosen service and both services named with counts
      - Every `ValueError` path, the cascade explanation text, and `contains_forbidden_wording` (flags "caused" and "Root Cause", ignores "because")
    - `tests/test_isolated_signal_wording.py`:
      - On `isolated_anomaly.jsonl` the explanation equals "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat evidence. Not escalated." and contains no "correlated"
      - The two-type and all-types variants of `isolated_signal_text`
      - A WARNING result whose `explanations` say "These events are correlated" yields a finding without that sentence
    - _Requirements: 1.3, 1.6, 1.7, 1.8, 1.11, 1.12, 2.3, 2.4, 2.5, 13.1, 13.8, 13.9_
  - [ ] 1.3 Write property test for incident evidence and wording
    - **Property 3: Incidents always have multi-event evidence and careful wording**
    - **Validates: Requirements 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 1.9, 1.14, 2.1, 2.3, 2.5, 13.4**
    - File: `tests/test_incident_properties.py`, using `tests/strategies_drift.py` events. Services come from three values, so multi-service groups and ties occur. `@settings(max_examples=50)`

- [ ] 2. Policy simulator in core/policy_engine.py
  - [ ] 2.1 Implement the rule table, recommendations and environment models
    - `PolicyRule` frozen dataclass with validating `__post_init__`, and `DEFAULT_POLICY_RULES` (PR-PRESERVE-EVIDENCE, PR-PAUSE-INGESTION, PR-ISOLATE-SERVICE with the rationales from requirement 3.2)
    - `ServiceState`, `SimulatedService`, `SimulatedEnvironment` (sorted unique entries, `get`, `with_service`), `ApprovalDecision` and `SimulationRecord`
    - `recommend_actions(incident, evidence_types, *, rules)` builds proposed actions with `ACT-{incident_id}-{action_type}`, `created_at = end_time`, `requested_by = "stitchguard-policy"` and the `audit_details` keys, keeping the first action per type in table order
    - `initial_environment(events, incidents)`: services targeted by an incident are `degraded` and all others `healthy`, with both flags false
    - Imports limited to the allowlist in requirement 5.1, with no `datetime.now`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 5.1, 5.3, 5.4_
  - [ ] 2.2 Implement approval decisions and simulation
    - `ApprovalRequiredError` and `InvalidTransitionError`
    - `decide`: proposed → approved or rejected, adding `approved_by`/`rejected_by` and `approval_decided_at`. Any other status raises
    - `simulate`: requires `approved`, UTC `executed_at >= created_at`, and the target present. Applies the isolate, pause or preserve effect to the target entry only, with already-present handling
    - Outcome text starts with "SIMULATION ONLY: " and says nothing was changed on the host
    - `approve_and_simulate` raises before doing anything when the decision does not approve
    - _Requirements: 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12, 4.13, 5.2_
  - [ ] 2.3 Write unit tests for the policy engine
    - `tests/test_policy_engine.py`:
      - Rule table contents and order, and `PolicyRule` validation
      - Each row of the recommendation table, plus action fields and `audit_details`
      - Initial environment states, each effect, and the already-present case
      - Outcome wording (prefix; none of "contained", "terminated", "blocked", "killed")
      - Every transition and error, `executed_at` checks, and no `datetime.now` in the source
    - _Requirements: 3.2, 3.3, 3.4, 3.6, 4.2, 4.5, 4.9, 4.10, 4.11, 4.13, 13.1_
  - [ ] 2.4 Write the host-API scanner, shared strategies and property tests for policy isolation and approval
    - `tests/host_api_scan.py`: an AST scanner covering non-allowlisted imports at any depth, `__import__`, `eval`, `exec`, `compile`, `open`, `breakpoint`, `importlib` calls and `builtins` references
    - `tests/strategies_autopsy.py`: bounded strategies for incidents, actions, environments and decisions, with identifiers from an alphabet that cannot form Forbidden_Wording
    - **Property 1: The host-API scanner has no blind spots and the policy module is clean**
    - **Validates: Requirements 5.1, 5.2, 13.2**
    - File: `tests/test_policy_isolation_properties.py`
    - **Property 2: No simulation without approval**
    - **Validates: Requirements 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.12, 13.3**
    - File: `tests/test_policy_properties.py`
    - Each property is a single test with `@settings(max_examples=50)`

- [ ] 3. Audit storage in database/storage.py
  - [ ] 3.1 Implement the configurable path and `SQLiteStorage`
    - `config.py`: `DATA_DIR`, `DEFAULT_DB_PATH`, `DB_PATH_ENV_VAR` and `resolve_db_path(environ=None)`, which reads only `STITCHGUARD_DB_PATH`
    - `StorageError`, plus `AuditEntry` with `as_json()`
    - `SQLiteStorage`:
      - Accepts a `Path` or `":memory:"`
      - One connection with `check_same_thread=False`, guarded by a `threading.Lock`
      - `initialize` creates the schema-v1 tables and index from the design, sets `PRAGMA foreign_keys = ON` and creates the parent directory
    - `save_incident` (upsert with `saved_seq`), `get_incident`, `list_incidents`, append-only `record_action` with before and after JSON, `list_actions`, `close` and context manager
    - Parameterized queries only. Translate the foreign-key `IntegrityError` and any call before `initialize` into `StorageError`. The only application import is `core.event_schema`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10, 6.11, 6.12, 6.13_
  - [ ] 3.2 Write unit and property tests for storage
    - `tests/test_storage.py`:
      - `:memory:` and `tmp_path` paths, idempotent `initialize`, and schema version 1
      - Upsert, `list_incidents` order and limit, append-only actions and the `incident_id` filter
      - The foreign-key error, use before `initialize`, and the `mode` CHECK rejecting a hand-written row
      - `resolve_db_path` with and without the variable
    - **Property 4: Storage round trip**
    - **Validates: Requirements 6.6, 6.7, 6.8, 6.9, 13.5**
    - File: `tests/test_storage_properties.py`, using `tests/strategies_autopsy.py`. `@settings(max_examples=50)`
    - _Requirements: 6.1, 6.2, 6.3, 6.10, 6.11, 13.1_

- [ ] 4. Pipeline in core/pipeline.py
  - [ ] 4.1 Implement `run_scenario`, `PipelineResult`, `ReplayFrame` and `export_incident`
    - `run_scenario(path, *, window_seconds)`: `replay_jsonl` → `correlate_events` → `detect_drift` per valid first-seen event → `build_incidents` → `recommend_actions` per incident → `initial_environment`. A missing file returns a result with the file-level issue and no outputs
    - `PipelineResult.frame(cursor)`:
      - Clamps the cursor and reveals events in file order
      - Keeps the alerts, incidents and findings whose events are all revealed, and sets `replay_time`
      - Sets `sutures` to every cross-lane link whose two events are revealed, even for incomplete records, sorted by the later event
    - `ReplayFrame.alert_level` and `sources`, plus `PipelineResult.incident` and `recommendations_for`
    - `export_incident(result, incident_id, audit)` returns sorted-key JSON with the note, incident, correlation, evidence events, alerts, recommendations and the supplied `AuditEntry.as_json()` dicts
    - No Streamlit, Plotly or `database` import, and no clock
    - Request recommendations for incident records only, never for findings
    - _Requirements: 2.7, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8, 7.9, 7.13_
  - [ ] 4.2 Write pipeline integration and frame tests
    - `tests/test_pipeline.py`:
      - The three fixture rows of the design's acceptance table
      - The missing-file path, and a `tmp_path` fixture copy with a malformed line and a `bool` metric
      - Repeat-run equality, `frame` clamping, the reveal rule and `replay_time`
      - Progressive sutures on the cascade: cursor 6 gives 0, 7 gives 1, 14 gives 2 with no incident, and 20 gives 2 with the incident. No suture ever joins two `group_id`s
      - `alert_level`, lookups, and byte-stable `export_incident`
    - _Requirements: 2.7, 7.3, 7.4, 7.5, 7.6, 7.7, 7.9, 7.10, 7.11, 7.12, 13.1, 13.10_

- [ ] 5. Autopsy command-center UI
  - [ ] 5.1 Implement the theme and replay controls with Auto-play
    - Confirm that the `.kiro/steering/architecture.md` "Design constraints" line allows timers only in the UI layer to drive the step function
    - `ui/theme.py`: scoped `.sg-*` CSS from the `ui-design.md` tokens (2px borders, hard offset shadows, monospace IDs, amber, orange, red and green), `SEVERITY_COLOURS` and `badge_html`
    - `ui/replay_controls.py`:
      - `next_cursor`, `autoplay_tick` and `AUTOPLAY_INTERVAL_SECONDS = 0.6`
      - `ensure_state`: on scenario change, reset the cursor to the end, set Auto-play off and restore the initial environment; also consume `sg_autoplay_stop`
      - Step, Reveal all and Reset buttons with `on_click` callbacks. Reset and Reveal all also stop Auto-play
      - The Auto-play `st.toggle`, plus the `st.fragment(run_every=…)` ticker that skips its in-run call via `sg_page_run`/`sg_ticker_seen_run` and calls `st.rerun()` after each tick
      - The "event N of M" and Replay_Time display, and the disabled states
    - _Requirements: 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.13_
  - [ ] 5.2 Implement the Autopsy timeline
    - `ui/incident_timeline.py`: `build_autopsy_figure(frame)`, with no Streamlit calls
      - Three fixed lanes, each present even when empty, and UTC x-axis
      - Per-level traces in green circles, amber diamonds and red crosses, with legend names
      - Hover with IDs, measurements and alert IDs, and axis titles with units
      - One dashed suture per `frame.sutures` link, with a midpoint `Δt +S s` label and `group_id` on hover
    - `render_autopsy_timeline(frame)` shows the chart plus the caption "Sutures show correlated evidence, not proven causation.", or the empty-state message at cursor 0
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7_
  - [ ] 5.3 Implement the evidence panel
    - `ui/evidence_panel.py`:
      - Incident selector, severity badge with text, ID, title, window, shared-key chips, rule IDs, explanations, Δt links and the alert table
      - The "CORRELATED, NOT PROVEN: shared keys and timing show a candidate relationship, not proof of origin." note
    - Findings only: an amber "ISOLATED SIGNAL, NOT ESCALATED" card showing the Isolated_Signal_Text, with no engine explanations and no correlated note
    - Neither: a green "No correlated incident" card with the cursor position. Returns the selected `IncidentRecord` or `None`
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_
  - [ ] 5.4 Implement the playbook panel
    - `ui/playbook_panel.py`:
      - Recommendation cards with type, rule ID, rationale, status and a "SIMULATION ONLY" tag
      - The operator input (default `local-operator`), and "Approve and simulate" and "Reject" buttons for proposed actions only
    - On a click: build an `ApprovalDecision` from the injected clock and call `approve_and_simulate` or `decide` with `executed_at = frame.replay_time`. Then save the incident and record each action with its before and after state. Update session state only after every call succeeds
    - Catch `StorageError`, `ApprovalRequiredError` and `ValueError`, show them with `st.error`, and leave state unchanged
    - Before/after table, audit history table from `list_actions`, and the "Export incident JSON" download named `{incident_id}.json`
    - "No containment recommended" when no incident is selected
    - _Requirements: 5.5, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 11.10_
  - [ ] 5.5 Compose the dashboard and app
    - `ui/dashboard.py`:
      - `render_header`: name, REPLAY badge, the `sg_scenario` select, per-source ACTIVE / NO DATA / DEGRADED status and the SIMULATION ONLY banner
      - `render_kpis`: five metrics for the frame
      - `render_event_stream`: newest first, monospace IDs and timestamps, and OK / WARN / CRIT badges
    - `app.py`:
      - Increments `sg_page_run`, then wraps `run_scenario` in `st.cache_data` and `SQLiteStorage(resolve_db_path())` in `st.cache_resource`
      - Lays out the Autopsy tab as stream, timeline and evidence in columns `[3, 6, 3]`, with the playbook below
      - Keeps the "Event records" tab, and the "Data quality" tab with added late-event, conflict and invalid-event tables
      - Keeps `load_scenario`, `workspace_readiness` and the readiness expander, and updates the footer
    - No import of `core.baseline_detector`, `core.sliding_window`, `correlate_events`, `build_incidents` or `recommend_actions`
    - _Requirements: 8.1, 8.2, 8.10, 8.11, 8.12, 8.13, 8.14_
  - [ ] 5.6 Write UI tests, the AppTest smoke test, and run the checkpoint
    - `tests/test_ui_pure.py`:
      - `next_cursor` bounds
      - `autoplay_tick` sequence equal to repeated Step calls, and stopping exactly at the end
      - `build_autopsy_figure` at cascade cursors 20 (two labelled sutures) and 7 (one), and for the isolated frame (none)
    - `tests/test_ui_boundaries.py`:
      - The UI import boundary, and no Streamlit, Plotly or database import in the pipeline
      - Timer-free `core/`, `adapters/` and `database/` (with `threading.Lock` allowed only in storage)
      - No Forbidden_Wording in UI source
    - `tests/test_app_autopsy_smoke.py`:
      - `STITCHGUARD_DB_PATH=":memory:"`, then `AppTest.from_file("app.py")` run for each of the three scenarios via `sg_scenario`
      - Assert no exception, plus the cascade incident ID with "CORRELATED, NOT PROVEN", the isolated "ISOLATED SIGNAL, NOT ESCALATED" with no `INC-`, and the normal "No correlated incident"
    - Run `ruff check .` and `pytest -q` once, with no watch mode, and fix failures. Confirm `core/event_schema.py` and `core/correlation_engine.py` are unchanged
    - Ensure all tests pass, and ask the user if questions arise
    - _Requirements: 8.1, 8.7, 8.9, 9.3, 9.4, 10.5, 13.6, 13.7, 13.10, 13.12_

- [ ] 6. MCP server (droppable)
  - [ ] 6.1 Implement the FastMCP server
    - Add `mcp>=1.2` to `requirements.txt` and install it
    - Create `mcp_server/__init__.py` and `mcp_server/stitchguard_mcp.py`:
      - `ensure_repo_on_path(sys.path, Path(__file__))` before project imports, with `# noqa: E402` on those lines only
      - `FastMCP("stitchguard")` with `list_scenarios`, `analyze_scenario`, `get_incident` and `explain_link`
      - Scenario resolution only against `SCENARIO_FILES` names and stems
      - `lru_cache` around `run_scenario`
      - `explain_link` returns "correlated, not proven" for incident groups and the Isolated_Signal_Text for finding groups
    - `mcp.run()` under `if __name__ == "__main__":`. Read-only: no storage import and no approval or simulation tool
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10, 12.11, 12.13_
  - [ ] 6.2 Test, register and verify the MCP server
    - `tests/test_mcp_server.py`:
      - Each tool's output on the fixtures, `explain_link` wording for both group kinds, and the unknown scenario, incident and event errors
      - The registered tool names, and `ensure_repo_on_path` behaviour
      - `runpy.run_path` by absolute path after `chdir` to `tmp_path`, finding the four tools
      - No `mcp` import outside `mcp_server/`
    - Add `"mcp_server"` to `CODE_ROOTS` in `tests/test_policy_safety.py`
    - Create `.kiro/settings/mcp.json` with the `stitchguard` entry from the design (`python -m mcp_server.stitchguard_mcp`, four tools auto-approved)
    - Check the Kiro panel's Output, "Kiro - MCP Logs", for a successful launch. If launch fails, document the user-level fallback with the absolute script path; do not commit it
    - Run `ruff check .` and `pytest -q` once and fix failures. Ensure all tests pass, and ask the user if questions arise
    - _Requirements: 12.1, 12.12, 13.11, 13.12_

## Notes

- There are 19 executable sub-tasks in 6 groups, 25 checkbox entries in total. No task is optional
- Group 6 is self-contained. Dropping it leaves groups 1 to 5 complete and passing, because no module outside `mcp_server/` imports `mcp` or `mcp_server`
- Task 2.4 holds two property tests in separate files, one test per property
- Property tests use `@settings(max_examples=50)` and a `# Feature: incident-autopsy-and-safe-response, Property N: <text>` comment, with bounded strategies, no sleeps, no wall-clock reads and no suppressed health checks
- Parallel tasks in a wave never write the same file. `tests/strategies_autopsy.py` is created in 2.4 and only read by 3.2

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1", "3.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "2.2"] },
    { "id": 2, "tasks": ["2.3", "2.4", "4.1"] },
    { "id": 3, "tasks": ["3.2", "4.2", "5.1"] },
    { "id": 4, "tasks": ["5.2", "5.3", "5.4"] },
    { "id": 5, "tasks": ["5.5"] },
    { "id": 6, "tasks": ["5.6"] },
    { "id": 7, "tasks": ["6.1"] },
    { "id": 8, "tasks": ["6.2"] }
  ]
}
```
