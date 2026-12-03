# Implementation Plan: Incident Autopsy and Safe Response

## Overview

Implementation language is Python, as in the design. Task groups follow the approved order: incident builder, policy simulator, audit storage, pipeline, Autopsy UI, and the droppable MCP server. The input is the `CorrelationReport` from `core/correlation_engine.py`, which is not modified. `core/event_schema.py` is not modified.

**Before task 1.1:** run `pip install -r requirements.txt`. On this machine `plotly` is missing, so `tests/test_app_smoke.py` fails at collection. The `PreTaskExec` quality gate runs `ruff check . && python -m pytest -q` and would stop every task until the package is installed.

The `.kiro/steering/architecture.md` timer rule was already updated during the spec revision. Task 5.1 only confirms the wording.

Group 7 is the polish pass (Requirement 14 and the amended criteria in Requirements 7 to 11 and 13). Each of its sub-tasks leaves `ruff check .` and `pytest -q` green, because the `PreTaskExec` gate runs both before the next task. That is why the tests that encode the old reveal rule are rewritten in the same task that changes the rule (7.2), and the alert-level test in the same task that tunes the fixture (7.1). `core/correlation_engine.py` and `core/event_schema.py` stay unchanged.

## Tasks

- [x] 1. Incident builder in core/incident_builder.py
  - [x] 1.1 Implement the models, wording helpers and `build_incidents`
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
  - [x] 1.2 Write unit tests for the incident builder and the isolated-signal wording
    - `tests/test_incident_builder.py`:
      - ID format, evidence order, alert IDs, severity copy, sequence steps and cross-lane links
      - Dominant service (3 vs 2 events takes the larger; 2 vs 2 takes the alphabetically first), with `process_id` from the chosen service and both services named with counts
      - Every `ValueError` path, the cascade explanation text, and `contains_forbidden_wording` (flags "caused" and "Root Cause", ignores "because")
    - `tests/test_isolated_signal_wording.py`:
      - On `isolated_anomaly.jsonl` the explanation equals "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat evidence. Not escalated." and contains no "correlated"
      - The two-type and all-types variants of `isolated_signal_text`
      - A WARNING result whose `explanations` say "These events are correlated" yields a finding without that sentence
    - _Requirements: 1.3, 1.6, 1.7, 1.8, 1.11, 1.12, 2.3, 2.4, 2.5, 13.1, 13.8, 13.9_
  - [x] 1.3 Write property test for incident evidence and wording
    - **Property 3: Incidents always have multi-event evidence and careful wording**
    - **Validates: Requirements 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 1.9, 1.14, 2.1, 2.3, 2.5, 13.4**
    - File: `tests/test_incident_properties.py`, using `tests/strategies_drift.py` events. Services come from three values, so multi-service groups and ties occur. `@settings(max_examples=50)`

- [x] 2. Policy simulator in core/policy_engine.py
  - [x] 2.1 Implement the rule table, recommendations and environment models
    - `PolicyRule` frozen dataclass with validating `__post_init__`, and `DEFAULT_POLICY_RULES` (PR-PRESERVE-EVIDENCE, PR-PAUSE-INGESTION, PR-ISOLATE-SERVICE with the rationales from requirement 3.2)
    - `ServiceState`, `SimulatedService`, `SimulatedEnvironment` (sorted unique entries, `get`, `with_service`), `ApprovalDecision` and `SimulationRecord`
    - `recommend_actions(incident, evidence_types, *, rules)` builds proposed actions with `ACT-{incident_id}-{action_type}`, `created_at = end_time`, `requested_by = "stitchguard-policy"` and the `audit_details` keys, keeping the first action per type in table order
    - `initial_environment(events, incidents)`: services targeted by an incident are `degraded` and all others `healthy`, with both flags false
    - Imports limited to the allowlist in requirement 5.1, with no `datetime.now`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 5.1, 5.3, 5.4_
  - [x] 2.2 Implement approval decisions and simulation
    - `ApprovalRequiredError` and `InvalidTransitionError`
    - `decide`: proposed → approved or rejected, adding `approved_by`/`rejected_by` and `approval_decided_at`. Any other status raises
    - `simulate`: requires `approved`, UTC `executed_at >= created_at`, and the target present. Applies the isolate, pause or preserve effect to the target entry only, with already-present handling
    - Outcome text starts with "SIMULATION ONLY: " and says nothing was changed on the host
    - `approve_and_simulate` raises before doing anything when the decision does not approve
    - _Requirements: 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12, 4.13, 5.2_
  - [x] 2.3 Write unit tests for the policy engine
    - `tests/test_policy_engine.py`:
      - Rule table contents and order, and `PolicyRule` validation
      - Each row of the recommendation table, plus action fields and `audit_details`
      - Initial environment states, each effect, and the already-present case
      - Outcome wording (prefix; none of "contained", "terminated", "blocked", "killed")
      - Every transition and error, `executed_at` checks, and no `datetime.now` in the source
    - _Requirements: 3.2, 3.3, 3.4, 3.6, 4.2, 4.5, 4.9, 4.10, 4.11, 4.13, 13.1_
  - [x] 2.4 Write the host-API scanner, shared strategies and property tests for policy isolation and approval
    - `tests/host_api_scan.py`: an AST scanner covering non-allowlisted imports at any depth, `__import__`, `eval`, `exec`, `compile`, `open`, `breakpoint`, `importlib` calls and `builtins` references
    - `tests/strategies_autopsy.py`: bounded strategies for incidents, actions, environments and decisions, with identifiers from an alphabet that cannot form Forbidden_Wording
    - **Property 1: The host-API scanner has no blind spots and the policy module is clean**
    - **Validates: Requirements 5.1, 5.2, 13.2**
    - File: `tests/test_policy_isolation_properties.py`
    - **Property 2: No simulation without approval**
    - **Validates: Requirements 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.12, 13.3**
    - File: `tests/test_policy_properties.py`
    - Each property is a single test with `@settings(max_examples=50)`

- [x] 3. Audit storage in database/storage.py
  - [x] 3.1 Implement the configurable path and `SQLiteStorage`
    - `config.py`: `DATA_DIR`, `DEFAULT_DB_PATH`, `DB_PATH_ENV_VAR` and `resolve_db_path(environ=None)`, which reads only `STITCHGUARD_DB_PATH`
    - `StorageError`, plus `AuditEntry` with `as_json()`
    - `SQLiteStorage`:
      - Accepts a `Path` or `":memory:"`
      - One connection with `check_same_thread=False`, guarded by a `threading.Lock`
      - `initialize` creates the schema-v1 tables and index from the design, sets `PRAGMA foreign_keys = ON` and creates the parent directory
    - `save_incident` (upsert with `saved_seq`), `get_incident`, `list_incidents`, append-only `record_action` with before and after JSON, `list_actions`, `close` and context manager
    - Parameterized queries only. Translate the foreign-key `IntegrityError` and any call before `initialize` into `StorageError`. The only application import is `core.event_schema`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10, 6.11, 6.12, 6.13_
  - [x] 3.2 Write unit and property tests for storage
    - `tests/test_storage.py`:
      - `:memory:` and `tmp_path` paths, idempotent `initialize`, and schema version 1
      - Upsert, `list_incidents` order and limit, append-only actions and the `incident_id` filter
      - The foreign-key error, use before `initialize`, and the `mode` CHECK rejecting a hand-written row
      - `resolve_db_path` with and without the variable
    - **Property 4: Storage round trip**
    - **Validates: Requirements 6.6, 6.7, 6.8, 6.9, 13.5**
    - File: `tests/test_storage_properties.py`, using `tests/strategies_autopsy.py`. `@settings(max_examples=50)`
    - _Requirements: 6.1, 6.2, 6.3, 6.10, 6.11, 13.1_

- [x] 4. Pipeline in core/pipeline.py
  - [x] 4.1 Implement `run_scenario`, `PipelineResult`, `ReplayFrame` and `export_incident`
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
  - [x] 4.2 Write pipeline integration and frame tests
    - `tests/test_pipeline.py`:
      - The three fixture rows of the design's acceptance table
      - The missing-file path, and a `tmp_path` fixture copy with a malformed line and a `bool` metric
      - Repeat-run equality, `frame` clamping, the reveal rule and `replay_time`
      - Progressive sutures on the cascade: cursor 6 gives 0, 7 gives 1, 14 gives 2 with no incident, and 20 gives 2 with the incident. No suture ever joins two `group_id`s
      - `alert_level`, lookups, and byte-stable `export_incident`
    - _Requirements: 2.7, 7.3, 7.4, 7.5, 7.6, 7.7, 7.9, 7.10, 7.11, 7.12, 13.1, 13.10_

- [x] 5. Autopsy command-center UI
  - [x] 5.1 Implement the theme and replay controls with Auto-play
    - Confirm that the `.kiro/steering/architecture.md` "Design constraints" line allows timers only in the UI layer to drive the step function
    - `ui/theme.py`: scoped `.sg-*` CSS from the `ui-design.md` tokens (2px borders, hard offset shadows, monospace IDs, amber, orange, red and green), `SEVERITY_COLOURS` and `badge_html`
    - `ui/replay_controls.py`:
      - `next_cursor`, `autoplay_tick` and `AUTOPLAY_INTERVAL_SECONDS = 0.6`
      - `ensure_state`: on scenario change, reset the cursor to the end, set Auto-play off and restore the initial environment; also consume `sg_autoplay_stop`
      - Step, Reveal all and Reset buttons with `on_click` callbacks. Reset and Reveal all also stop Auto-play
      - The Auto-play `st.toggle`, plus the `st.fragment(run_every=…)` ticker that skips its in-run call via `sg_page_run`/`sg_ticker_seen_run` and calls `st.rerun()` after each tick
      - The "event N of M" and Replay_Time display, and the disabled states
    - _Requirements: 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.13_
  - [x] 5.2 Implement the Autopsy timeline
    - `ui/incident_timeline.py`: `build_autopsy_figure(frame)`, with no Streamlit calls
      - Three fixed lanes, each present even when empty, and UTC x-axis
      - Per-level traces in green circles, amber diamonds and red crosses, with legend names
      - Hover with IDs, measurements and alert IDs, and axis titles with units
      - One dashed suture per `frame.sutures` link, with a midpoint `Δt +S s` label and `group_id` on hover
    - `render_autopsy_timeline(frame)` shows the chart plus the caption "Sutures show correlated evidence, not proven causation.", or the empty-state message at cursor 0
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7_
  - [x] 5.3 Implement the evidence panel
    - `ui/evidence_panel.py`:
      - Incident selector, severity badge with text, ID, title, window, shared-key chips, rule IDs, explanations, Δt links and the alert table
      - The "CORRELATED, NOT PROVEN: shared keys and timing show a candidate relationship, not proof of origin." note
    - Findings only: an amber "ISOLATED SIGNAL, NOT ESCALATED" card showing the Isolated_Signal_Text, with no engine explanations and no correlated note
    - Neither: a green "No correlated incident" card with the cursor position. Returns the selected `IncidentRecord` or `None`
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_
  - [x] 5.4 Implement the playbook panel
    - `ui/playbook_panel.py`:
      - Recommendation cards with type, rule ID, rationale, status and a "SIMULATION ONLY" tag
      - The operator input (default `local-operator`), and "Approve and simulate" and "Reject" buttons for proposed actions only
    - On a click: build an `ApprovalDecision` from the injected clock and call `approve_and_simulate` or `decide` with `executed_at = frame.replay_time`. Then save the incident and record each action with its before and after state. Update session state only after every call succeeds
    - Catch `StorageError`, `ApprovalRequiredError` and `ValueError`, show them with `st.error`, and leave state unchanged
    - Before/after table, audit history table from `list_actions`, and the "Export incident JSON" download named `{incident_id}.json`
    - "No containment recommended" when no incident is selected
    - _Requirements: 5.5, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 11.10_
  - [x] 5.5 Compose the dashboard and app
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
  - [x] 5.6 Write UI tests, the AppTest smoke test, and run the checkpoint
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

- [x] 6. MCP server (droppable)
  - [x] 6.1 Implement the FastMCP server
    - Add `mcp>=1.2` to `requirements.txt` and install it
    - Create `mcp_server/__init__.py` and `mcp_server/stitchguard_mcp.py`:
      - `ensure_repo_on_path(sys.path, Path(__file__))` before project imports, with `# noqa: E402` on those lines only
      - `FastMCP("stitchguard")` with `list_scenarios`, `analyze_scenario`, `get_incident` and `explain_link`
      - Scenario resolution only against `SCENARIO_FILES` names and stems
      - `lru_cache` around `run_scenario`
      - `explain_link` returns "correlated, not proven" for incident groups and the Isolated_Signal_Text for finding groups
    - `mcp.run()` under `if __name__ == "__main__":`. Read-only: no storage import and no approval or simulation tool
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10, 12.11, 12.13_
  - [x] 6.2 Test, register and verify the MCP server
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

- [x] 7. Live escalation and Autopsy UI polish
  - [x] 7.1 Tune the Cascade_Fixture and test its facts
    - In `scenarios/cascading_failure.jsonl`, change only the metric values listed in the design's "Cascade_Fixture tuning" tables (`cascade-proc-03` to `-06`, `cascade-net-04` to `-07`). Every other field and all seven heartbeat lines stay byte-identical
    - `tests/test_cascade_fixture.py`:
      - The tuned values lie in the WARNING-only ranges read from `DEFAULT_BASELINE_RULES` (not hard-coded thresholds)
      - Every process and network alert from `detect_drift` is WARNING, and each event raises two alerts
      - The full run has 40 alerts: 35 WARNING and 5 CRITICAL, all CRITICAL on `cascade-hb-05`, `-06` and `-07`
      - The heartbeat metric values equal the pre-tuning values
    - Rewrite `tests/test_pipeline.py::test_alert_level_reports_the_strongest_revealed_alert`: `cascade-proc-03` is `"warning"`, and `cascade-hb-05` is `"none"` at cursor 17 and `"critical"` at cursor 18
    - Run `pytest -q` and confirm `tests/test_scenario_cascading.py`, `tests/test_scenario_contracts.py`, `tests/test_incident_builder.py`, `tests/test_mcp_server.py` and the full-result rows of `tests/test_pipeline.py` still pass unchanged
    - _Requirements: 7.11, 14.6, 14.7, 13.14_
  - [x] 7.2 Compute replay frames from the Prefix_Result in core/pipeline.py
    - Move steps 2 to 6 of `run_scenario` into a public `analyse_events(events, *, source_name, issues=(), records_seen=None, window_seconds)`. `run_scenario` calls `replay_jsonl` and then `analyse_events`
    - Add `PipelineResult.window_seconds` (default `CORRELATION_WINDOW_SECONDS`)
    - Add `ReplayFrame.analysis` (the Prefix_Result) and `ReplayFrame.time_span`, plus `recommendations`, `initial_environment`, `incident` and `recommendations_for` delegating to `analysis`
    - Rewrite `PipelineResult.frame(cursor)` per the design: clamp, run `analyse_events` on `events[:cursor]` with `issues=()` and `records_seen=cursor`, take alerts, records and sutures from that run, `replay_time` from the prefix and `time_span` from all events. No cache, no clock, no module-level state. Update the module and class docstrings, which still describe the filter rule
    - Rewrite the tests that encode the old reveal rule:
      - `tests/test_pipeline.py::test_frame_reveals_records_only_when_all_their_events_are_revealed` becomes `test_frame_matches_a_fresh_analysis_of_the_prefix`
      - `test_cascade_incident_and_isolated_finding_appear_on_their_last_event`: drop `cascade.frame(19).incidents == ()`; assert the incident is present from cursor 7; keep the isolated assertions
      - `test_cascade_sutures_appear_progressively_before_the_incident` becomes `..._with_the_escalating_incident`: same suture pairs, HIGH incident at 7 and 13, CRITICAL at 14 and 20
      - `test_no_suture_joins_two_correlation_groups`: take group membership from `frame.analysis.report`
      - `tests/test_ui_pure.py::test_cascade_frame_at_cursor_7_has_one_suture_and_no_incident` becomes `..._and_a_high_incident`
    - _Requirements: 7.6, 7.7, 14.1, 14.2, 14.3, 14.18, 13.12_
  - [x] 7.3 Write the escalation and prefix unit tests
    - `tests/test_cascade_fixture.py`: the escalation table for every cursor 0 to 20 (WARNING finding `FND-cascade-proc-01-20261201T100000Z` at 1 to 6; HIGH `INC-cascade-proc-01-20261201T100000Z` with preserve_evidence and pause_ingestion at 7 to 13; CRITICAL with the same ID and all three actions at 14 to 20; stable action IDs)
    - `tests/test_pipeline.py`:
      - `analyse_events` on each fixture's replayed events equals `run_scenario` on that file
      - `frame(k).time_span` is the full span at every cursor, including 0
      - The isolated finding appears at cursors 8 to 15 only, with no incident at any cursor; normal has no alerts at any cursor
      - `frame(k).recommendations` and `initial_environment` come from the Prefix_Result (the service is `healthy` at cursor 6 and `degraded` at 7)
    - _Requirements: 7.6, 13.10, 13.14, 14.8, 14.9, 14.10, 14.17_
  - [x] 7.4 Write property test for prefix frames
    - **Property 5: A replay frame equals a fresh analysis of the revealed prefix**
    - **Validates: Requirements 7.6, 7.7, 14.1, 14.2, 14.3, 13.13**
    - File: `tests/test_pipeline_prefix_properties.py`, using `tests/strategies_drift.py` events with services from three values. One test over every cursor `0..len(E)` per example, `@settings(max_examples=50)` and the `# Feature: incident-autopsy-and-safe-response, Property 5: ...` comment
  - [x] 7.5 Add `reapply_simulations` to core/policy_engine.py
    - Pure function per the design: requires every action to be `simulated` (else `ApprovalRequiredError` naming the action, nothing applied), applies effects in order with the same private helper `simulate` uses, skips an absent target, adds no import
    - `tests/test_policy_engine.py`: each effect, ordering, the already-present no-op, the absent-target skip and the non-`simulated` error for `proposed`, `approved` and `rejected`
    - Confirm Property 1 (`tests/test_policy_isolation_properties.py`) still reports no finding for the module
    - _Requirements: 14.12, 14.13, 5.1, 5.2, 5.3_
  - [x] 7.6 Rework session state, Reset and the derived Simulated_Environment
    - `ui/replay_controls.py`:
      - Replace `ENVIRONMENT_KEY` (`sg_environment`) with `SIMULATED_ACTIONS_KEY` (`sg_simulated_actions`, a tuple)
      - `ensure_state` sets it to `()` on scenario change, with `sg_action_status` and `sg_last_simulation` cleared
      - `apply_command(state, "reset", total)` also clears all three. Step and Reveal all leave them unchanged
      - `render_replay_controls(result, frame_for=None)` gets each frame through `frame_for` (default `result.frame`)
    - `ui/playbook_panel.py`:
      - `current_environment(state, frame)` returns `reapply_simulations(frame.initial_environment, state[SIMULATED_ACTIONS_KEY])`
      - `handle_approve` and `handle_reject` take the frame: recommendations from `frame.recommendations_for`, the incident saved from `frame.incident(...)`, `executed_at = frame.replay_time`
      - On success `handle_approve` appends `record.action` to `sg_simulated_actions`. Session state still changes only after every policy and storage call succeeds
      - Statuses stay keyed by `action_id`
    - `tests/test_ui_session_state.py`, with plain dict state and an in-memory `SQLiteStorage`:
      - Reset clears the three keys and keeps the audit rows
      - Scenario change clears them
      - Approving preserve_evidence and pause_ingestion at cursor 10 (HIGH) keeps both `simulated` at cursor 20 (CRITICAL), with only `isolate_service` proposed
      - `current_environment` at cursor 20 re-applies the HIGH-time effect onto the CRITICAL frame's initial environment
      - The stored incident is the HIGH version after the first approval and the CRITICAL version after an approval at cursor 20
      - A storage failure leaves the state unchanged
    - _Requirements: 8.4, 11.3, 11.4, 11.6, 11.10, 14.11, 14.14, 14.15, 14.16, 13.15_
  - [x] 7.7 Restyle the Autopsy timeline
    - `ui/incident_timeline.py`:
      - `FIGURE_HEIGHT = 460`
      - Fixed `xaxis.range` from `frame.time_span` with 2 s padding at each end; the lane anchor uses `time_span[0]`
      - Suture lines: dashed, width 3, `#00FF66`
      - One stitch-marker trace per suture on an invisible numeric `yaxis2` (`overlaying="y"`, range `[-0.5, 2.5]`), with four `x-thin` markers at 0.2 to 0.8 (size 8, line width 1.5, `#00FF66`), `showlegend=False`, `hoverinfo="skip"` and `meta` with `group_id` and `role="stitch"`
      - Δt label font size 15. Critical-alert markers keep `symbol="x"`
    - `tests/test_ui_timeline_style.py`:
      - Height 460, and the same x range at cursors 1, 7 and 20 for the cascade
      - Suture width, colour and dash
      - Four `x-thin` stitch markers per suture, positioned between the lane indices of the endpoints
      - Stitch symbol differs from the critical symbol; annotation font size 15
      - No stitch trace in the legend, and none at cursor 6
    - _Requirements: 9.3, 9.8, 9.9, 9.10, 13.15_
  - [x] 7.8 Update the evidence panel
    - `ui/evidence_panel.py`:
      - Move the alert table into `st.expander(f"Alerts ({len(record.alerts)})", expanded=False)`
      - Add the pure helper `incident_offset_text(step, start_time)` and use it for the probable-sequence suffix ("T+S s") instead of the previous-step offset. `SequenceStep` and the builder are unchanged
    - `tests/test_ui_evidence.py`:
      - `incident_offset_text` gives "T+0 s", "T+17 s" and "T+34 s" for the full cascade steps, and "T+4.5 s" for 4.5 s
      - `incident_summary_html` for the cascade at cursor 20 contains the three T+ texts
      - The alert count of the selected record is 14 at cursor 7, 28 at 14 and 40 at 20
    - _Requirements: 10.1, 10.6, 10.7, 13.15_
  - [x] 7.9 Update the playbook labels, audit columns and export
    - `ui/playbook_panel.py`:
      - Button label "Approve & simulate", with the key `approve-{action_id}` unchanged and help text naming SIMULATION ONLY
      - `audit_rows` column order: Sequence, Status, Action ID, Action type, Actor, Executed at (UTC), Outcome
      - The export calls `export_incident(frame.analysis, ...)`
    - `tests/test_ui_playbook.py`:
      - `audit_rows` keys in that order, and one approval producing an `approved` and a `simulated` row that differ in the Status column
      - The export at cursor 10 holds the HIGH incident and two recommendations
      - No Forbidden_Wording in the panel constants
    - _Requirements: 5.5, 11.2, 11.8, 11.9, 13.15_
  - [x] 7.10 Wire the app, column ratios and the default scenario
    - `config.py`: `DEFAULT_SCENARIO = "Cascading Failure"`
    - `ui/dashboard.py`: `render_header(..., default=None)` passes `index=options.index(default)` when the default is listed, else 0
    - `app.py`:
      - Add `_cached_frame(path, cursor)` with `st.cache_data`, and pass `lambda k: _cached_frame(path, k)` to `render_replay_controls`
      - Pass the returned frame to every panel and to `render_playbook`
      - Autopsy columns `[1, 2, 1.3]`
      - Pass `default=DEFAULT_SCENARIO` to the header
      - The import boundary of 8.1 still holds
    - `tests/test_app_autopsy_smoke.py`:
      - A first run with no selection has `sg_scenario == "Cascading Failure"`, the cascade incident ID, an "Alerts (40)" expander and at least one "Approve & simulate" button
      - Reset then Step to cursor 7 shows a HIGH badge and "Alerts (14)"
      - The existing per-scenario checks still pass
    - Add a `tests/test_ui_boundaries.py` check that `DEFAULT_SCENARIO` is a key of `SCENARIO_FILES`
    - _Requirements: 8.1, 8.12, 8.15, 14.4, 14.5, 13.6, 13.15_
  - [x] 7.11 Checkpoint: run the full suite and confirm the frozen modules
    - Run `ruff check .` and `pytest -q` once, with no watch mode, and fix failures
    - Confirm with `git diff --stat` that `core/event_schema.py` and `core/correlation_engine.py` are unchanged
    - Ensure all tests pass, and ask the user if questions arise
    - _Requirements: 13.12_

## Notes

- There are 30 executable sub-tasks in 7 groups, 37 checkbox entries in total (group 7 adds 11 sub-tasks). No task is optional
- Group 7 tests that touch the UI go into new files (`tests/test_ui_session_state.py`, `tests/test_ui_timeline_style.py`, `tests/test_ui_evidence.py`, `tests/test_ui_playbook.py`), so sub-tasks 7.3 and 7.6 to 7.8 can share a wave without writing the same file
- In the dependency graph group 7 starts after wave 8, which holds the open task 6.2. Group 7 does not depend on 6.2. When the tasks are started one at a time, group 7 can be run before 6.2 finishes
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
    { "id": 8, "tasks": ["6.2"] },
    { "id": 9, "tasks": ["7.1", "7.5"] },
    { "id": 10, "tasks": ["7.2"] },
    { "id": 11, "tasks": ["7.3", "7.4", "7.6", "7.7", "7.8"] },
    { "id": 12, "tasks": ["7.9"] },
    { "id": 13, "tasks": ["7.10"] },
    { "id": 14, "tasks": ["7.11"] }
  ]
}
```
