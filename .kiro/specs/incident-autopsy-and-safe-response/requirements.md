# Requirements Document

## Introduction

This feature completes StitchGuard end to end. It starts where the drift-and-correlation-engine feature stops: that feature's `CorrelationReport` and its `CorrelationResult` records are the only input to incident construction. The feature realizes SPEC-05 (SG-05.1 to SG-05.6) and SPEC-06 (SG-06.1 to SG-06.6) and follows every document in `.kiro/steering/`.

It adds six parts, in this order:

1. An incident builder (`core/incident_builder.py`) that turns each HIGH or CRITICAL `CorrelationResult` into a `CorrelatedIncident` with a deterministic ID, ordered evidence, alert IDs and a "probable sequence" explanation. WARNING results become "isolated signal, not escalated" findings and never become incidents.
2. A policy simulator (`core/policy_engine.py`) with a rule table that recommends `ContainmentAction` records. A recommended action is simulated only after explicit approval, and the simulation changes only an in-memory `SimulatedEnvironment`.
3. Audit storage (`database/storage.py`) on the standard-library `sqlite3` module, with tables for incidents and actions.
4. A pipeline (`core/pipeline.py`) whose `run_scenario(path)` returns everything the UI shows.
5. An "Autopsy" command-center UI in Streamlit in the near-black neobrutalist style of `ui-design.md`.
6. A droppable MCP server (`mcp_server/stitchguard_mcp.py`) that exposes read-only analysis tools to Kiro.

`core/event_schema.py` stays unchanged. Its `CorrelatedIncident` and `ContainmentAction` models already carry every field this feature needs.

Correlation is a hypothesis. No output of this feature states or implies that one event caused another. Every containment action is an application-level rehearsal and never touches the host.

A later polish pass adds live escalation (Requirement 14): each Replay_Frame is computed from the Prefix_Result of the revealed events, so the cascade grows from an isolated signal to a HIGH and then a CRITICAL incident while the operator steps. The same pass tunes the Cascade_Fixture so that escalation is visible, and amends the timeline, evidence panel, playbook and default-scenario criteria in Requirements 7 to 11 and 13. The correlation engine and `core/event_schema.py` stay unchanged.

## Glossary

- **Correlation_Report**: the `CorrelationReport` returned by `correlate_events` in `core/correlation_engine.py`.
- **Correlation_Result**: one `CorrelationResult` in a Correlation_Report, with fields `group_id`, `severity`, `sources`, `event_ids`, `alert_ids`, `shared_keys`, `window_start`, `window_end`, `time_deltas`, `rule_ids`, `explanations` and `window_seconds`.
- **Incident_Builder**: the `build_incidents` function in `core/incident_builder.py`.
- **Incident**: a `CorrelatedIncident` from `core/event_schema.py`.
- **Incident_Record**: a frozen model that pairs one Incident with its Correlation_Result, its member alerts, its Sequence_Steps and its Cross_Lane_Links.
- **Isolated_Finding**: a frozen record built from a WARNING Correlation_Result and labelled "isolated signal, not escalated". It is never an Incident.
- **First_Evidence_Event**: the earliest event of a Correlation_Result by `(timestamp, event_id)`. It is the first observation in the probable sequence and is never labelled a root cause.
- **Dominant_Service**: the `service_id` with the most evidence events in a Correlation_Result, with ties broken by ascending alphabetical order.
- **Dominant_Process**: the `process_id` with the most evidence events among the events of the Dominant_Service, with ties broken by ascending alphabetical order.
- **Sequence_Step**: one entry of the probable sequence: an event type, the ID and timestamp of its first event in the group, and its offset in seconds from the previous step.
- **Cross_Lane_Link**: a `TimeDelta` of a Correlation_Result whose two events have different event types, tagged with the `group_id` it belongs to. The UI draws it as a Suture.
- **Suture**: a 3-pixel dashed `#00FF66` line with Stitch_Markers in the Autopsy timeline that joins the two events of a Cross_Lane_Link of the Replay_Frame's Prefix_Result and is labelled with Δt. A Suture appears on the first frame whose Prefix_Result holds its Cross_Lane_Link.
- **Stitch_Marker**: a small thin-cross marker (Plotly symbol `x-thin`) drawn along a Suture. It differs from the `x` symbol of critical-alert event markers.
- **Isolated_Signal_Text**: the finding explanation `"Isolated signal: {n} source ({sources}), no corroborating {missing} evidence. Not escalated."`, where `missing` lists the event types among process, network and heartbeat that are absent from the finding, joined with " or ". For example: "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat evidence. Not escalated."
- **Forbidden_Wording**: any case-insensitive whole-word match of "cause", "caused", "causes" or "causing", or the phrase "root cause". The word "because" is not Forbidden_Wording.
- **Policy_Rule**: one row of the policy rule table: `rule_id`, the severities it applies to, the event types it requires, the `ActionType` it recommends and a one-line rationale.
- **Policy_Engine**: the recommendation and simulation functions in `core/policy_engine.py`.
- **Simulated_Environment**: an immutable in-memory model of services and their states (`healthy`, `degraded`, `isolated`), ingestion flag and evidence-preserved flag. It has no link to any real host.
- **Approval_Decision**: an explicit record of a human decision (actor, approved or not, decision time).
- **Simulation_Record**: the result of one simulation: the SIMULATED action, the Simulated_Environment before, and the Simulated_Environment after.
- **Host_API**: any module or call that can reach the operating system, processes, files, network or shell, including `subprocess`, `os`, `os.system`, `os.kill`, `signal`, `socket`, `shutil`, `ctypes`, `multiprocessing`, `importlib`, and the built-ins `__import__`, `eval`, `exec`, `compile` and `open`.
- **Storage**: the `SQLiteStorage` class in `database/storage.py`.
- **Pipeline**: the `run_scenario` function in `core/pipeline.py` and the `PipelineResult` it returns.
- **Replay_Frame**: the view of a scenario after the first N events in file order have been revealed. Its alerts, Incident_Records, Isolated_Findings, recommendations, initial Simulated_Environment and Sutures come from the Prefix_Result of those N events. Only the Scenario_Time_Span comes from unrevealed events.
- **Prefix_Result**: the PipelineResult of running the analysis steps of the Pipeline (alert derivation, correlation, incident construction, recommendation and initial environment) on the first N events of a scenario in file order, as if the file ended after event N.
- **Scenario_Time_Span**: the earliest and latest event timestamps of the whole scenario. It fixes the timeline x-axis.
- **Cascade_Fixture**: the file `scenarios/cascading_failure.jsonl`.
- **Incident_Offset**: the time from an Incident's `start_time` to a Sequence_Step's `first_seen`, shown as "T+S s".
- **Session_Simulations**: the `simulated` actions recorded in the current Streamlit session, in the order they were simulated. The session action statuses (by `action_id`) are kept next to them.
- **Step_Function**: the pure function `next_cursor(command, cursor, total)` in `ui/replay_controls.py`, used by the Step button and by Auto_Play.
- **Auto_Play**: a UI-layer toggle that, about every 0.6 seconds, advances the cursor by calling the Step_Function, and stops when all events are revealed.
- **Replay_Time**: the latest event timestamp among the revealed events of a Replay_Frame (event time, UTC).
- **Processing_Time**: wall-clock UTC time read through an injected clock. It is used only for the time an Approval_Decision was made.
- **Autopsy_UI**: the Streamlit command center rendered by `app.py` and the `ui/` modules.
- **MCP_Server**: the FastMCP server in `mcp_server/stitchguard_mcp.py`.

## Requirements

### Requirement 1: Incident construction

**User Story:** As an incident responder, I want each multi-source correlation turned into an incident record with ordered evidence and a careful explanation, so that I can see what was linked and why without being told a cause.

#### Acceptance Criteria

1. THE Incident_Builder SHALL accept a Correlation_Report, the sequence of `NormalizedEvent` records it was computed from and the `DriftAlert` records behind its alert IDs, and SHALL return a result holding a tuple of Incident_Records and a tuple of Isolated_Findings.
2. WHEN a Correlation_Result has severity HIGH or CRITICAL, THE Incident_Builder SHALL produce exactly one Incident_Record for it.
3. THE Incident_Builder SHALL set `incident_id` to `INC-{first_event_id}-{window_start}` where `first_event_id` is the First_Evidence_Event ID and `window_start` is formatted as `YYYYMMDDTHHMMSSZ` in UTC, so that the same Correlation_Result always yields the same `incident_id`.
4. THE Incident_Builder SHALL set `evidence_event_ids` to the Correlation_Result `event_ids` in the same order (ascending by `(timestamp, event_id)`) and `alert_ids` to the Correlation_Result `alert_ids`.
5. THE Incident_Builder SHALL copy `severity` from the Correlation_Result without changing it, set `start_time` and `end_time` to `window_start` and `window_end`, set `correlation_window_seconds` to `window_seconds`, set `status` to `open` and leave `causal_status` as `unproven`.
6. THE Incident_Builder SHALL set `host_id` to the shared host of the Correlation_Result, `service_id` to the Dominant_Service and `process_id` to the Dominant_Process.
7. WHEN the evidence events of an Incident span more than one `service_id` or `process_id`, THE Incident_Builder SHALL name every distinct value in the explanation, with its evidence event count.
8. THE Incident_Builder SHALL build one Sequence_Step per distinct event type in the group, ordered by the timestamp of the first event of that type, and SHALL start the explanation with "Probable sequence (correlated, not proven): " followed by the steps, then append the Correlation_Result explanations.
9. THE Incident_Builder SHALL produce `title` and `explanation` text that contains no Forbidden_Wording.
10. THE Incident_Builder SHALL record in each Incident_Record the Correlation_Result, the `DriftAlert` records whose IDs are in `alert_ids`, the Sequence_Steps and the Cross_Lane_Links.
11. IF an event ID of a HIGH or CRITICAL Correlation_Result is missing from the supplied events, THEN THE Incident_Builder SHALL raise `ValueError` naming the event ID and the `group_id`.
12. IF a HIGH or CRITICAL Correlation_Result has fewer than two event IDs, or a `window_seconds` above the `CorrelatedIncident` limit of 300, THEN THE Incident_Builder SHALL raise `ValueError` naming the `group_id`.
13. THE Incident_Builder SHALL return Incident_Records sorted by `(start_time, incident_id)`.
14. THE Incident_Builder SHALL return equal output for equal input regardless of the order of the supplied events, and SHALL read no wall clock.

### Requirement 2: Isolated signal findings

**User Story:** As an incident responder, I want a single-source anomaly shown as an isolated signal, so that I see it without the tool inventing an incident chain.

#### Acceptance Criteria

1. WHEN a Correlation_Result has severity WARNING, THE Incident_Builder SHALL produce exactly one Isolated_Finding for it and SHALL NOT produce an Incident for it.
2. THE Isolated_Finding SHALL carry `finding_id` (`FND-{first_event_id}-{window_start}` in the format of 1.3), the label "isolated signal, not escalated", severity WARNING, `event_ids`, `alert_ids`, `sources`, the event types present, `shared_keys`, `rule_ids`, `window_start`, `window_end`, the member alerts and an explanation.
3. THE Incident_Builder SHALL set the Isolated_Finding explanation to the Isolated_Signal_Text and SHALL NOT copy the Correlation_Result `explanations` into it.
4. WHEN every event type is present in a single-source finding, THE Incident_Builder SHALL end the Isolated_Signal_Text with "no corroborating evidence from another source. Not escalated." instead of listing missing types.
5. THE Isolated_Finding explanation SHALL NOT contain the word "correlated" in any letter case and SHALL contain no Forbidden_Wording.
6. THE Incident_Builder SHALL return Isolated_Findings sorted by `(window_start, finding_id)`.
7. THE Policy_Engine SHALL produce no recommendation for an Isolated_Finding.

### Requirement 3: Policy recommendations

**User Story:** As an incident responder, I want explained containment recommendations for each incident, so that I can choose a safe response to rehearse.

#### Acceptance Criteria

1. THE Policy_Engine SHALL define the Policy_Rule table as an immutable tuple of frozen records and SHALL accept a replacement table as a parameter.
2. THE default Policy_Rule table SHALL contain these rules, in this order:

   | Rule_ID | Severities | Required event types | Action | Rationale |
   |---|---|---|---|---|
   | PR-PRESERVE-EVIDENCE | high, critical | none | preserve_evidence | Linked evidence should be kept intact before any containment step is rehearsed. |
   | PR-PAUSE-INGESTION | high, critical | network | pause_ingestion | Outbound network drift is part of the correlated evidence, so pausing the service's work intake in the rehearsal limits further transfer while the evidence is reviewed. |
   | PR-ISOLATE-SERVICE | critical | none | isolate_service | Critical drift across several sources on one service, so rehearsing isolation shows the containment scope without touching the host. |

3. WHEN asked for recommendations for an Incident and the set of event types in its evidence, THE Policy_Engine SHALL return one `ContainmentAction` per Policy_Rule whose severities include the Incident severity and whose required event types are all present, in table order, keeping only the first action of each `ActionType`.
4. THE Policy_Engine SHALL create each recommended action with `status` `proposed`, `mode` `simulation`, `action_id` `ACT-{incident_id}-{action_type}`, `incident_id` of the Incident, `created_at` equal to the Incident `end_time`, no `executed_at`, `requested_by` `stitchguard-policy`, `rationale` from the Policy_Rule, and `audit_details` holding `policy_rule_id`, `target_host_id`, `target_service_id`, `evidence_count` and `simulation_only` set to true.
5. THE Policy_Engine SHALL produce recommendations without side effects and SHALL return equal output for equal input.
6. IF a Policy_Rule has an empty rule ID, no severities or an empty rationale, THEN THE Policy_Engine SHALL raise `ValueError` naming the rule.

### Requirement 4: Approval-gated simulation

**User Story:** As an incident responder, I want a containment action simulated only after I approve it, with the before and after state recorded, so that I can rehearse a response and keep control.

#### Acceptance Criteria

1. THE Policy_Engine SHALL define service states `healthy`, `degraded` and `isolated`, and a Simulated_Environment holding one entry per `(host_id, service_id)` with its state, an ingestion-paused flag and an evidence-preserved flag, sorted by `(host_id, service_id)`.
2. WHEN building the initial Simulated_Environment from events and Incidents, THE Policy_Engine SHALL add one entry per distinct `(host_id, service_id)` in the events, set the state to `degraded` when an Incident targets that service and to `healthy` otherwise, and set both flags to false.
3. WHEN given a `proposed` action and an Approval_Decision with `approved` true, THE Policy_Engine SHALL return the action with status `approved` and add `approved_by` and `approval_decided_at` to `audit_details`.
4. WHEN given a `proposed` action and an Approval_Decision with `approved` false, THE Policy_Engine SHALL return the action with status `rejected` and add `rejected_by` and `approval_decided_at` to `audit_details`.
5. IF an Approval_Decision is applied to an action whose status is not `proposed`, THEN THE Policy_Engine SHALL raise an error naming the `action_id` and its status.
6. IF a simulation is requested for an action whose status is not `approved`, THEN THE Policy_Engine SHALL raise an approval-required error naming the `action_id` and SHALL leave the Simulated_Environment unchanged.
7. WHEN simulating an `approved` action, THE Policy_Engine SHALL return a Simulation_Record whose before state equals the input Simulated_Environment and whose action has status `simulated`, `executed_at` set to the supplied time and an outcome text.
8. WHEN simulating, THE Policy_Engine SHALL change only the target entry named by `target_host_id` and `target_service_id`: `isolate_service` sets the state to `isolated`, `pause_ingestion` sets the ingestion-paused flag, and `preserve_evidence` sets the evidence-preserved flag.
9. WHEN the target entry already has the effect of the action, THE Policy_Engine SHALL return an after state equal to the before state and an outcome that says the effect was already present.
10. THE Policy_Engine SHALL start every outcome with "SIMULATION ONLY: ", state that no host, process, network or service was changed, and never state that anything was really contained, terminated or blocked.
11. IF the supplied execution time is earlier than the action `created_at`, is not UTC, or the target entry is not in the Simulated_Environment, THEN THE Policy_Engine SHALL raise `ValueError` naming the `action_id`.
12. THE Policy_Engine SHALL provide a single approve-and-simulate operation that applies an approving Approval_Decision and then simulates, and that raises the approval-required error without simulating when the decision does not approve.
13. THE Policy_Engine SHALL use event time for `created_at` and `executed_at` and SHALL use Processing_Time only for `approval_decided_at`, read from an injected clock value, never from a wall-clock call inside the module.

### Requirement 5: Simulation-only boundary

**User Story:** As a security reviewer, I want proof that the policy code cannot reach the host, so that a rehearsal can never become a real action.

#### Acceptance Criteria

1. THE Policy_Engine module SHALL import only `__future__`, `collections.abc`, `dataclasses`, `datetime`, `enum`, `typing`, `pydantic` and `core.event_schema`.
2. THE Policy_Engine module SHALL NOT import or call any Host_API, including through an alias, a nested scope, `__import__` or `importlib`.
3. THE Policy_Engine SHALL change state only by returning new immutable values and SHALL hold no module-level mutable state.
4. THE `ContainmentAction` contract SHALL remain unchanged, with no field for a command, script or host payload.
5. THE Autopsy_UI SHALL label every recommended action, approval control and simulation result "SIMULATION ONLY".

### Requirement 6: Audit storage

**User Story:** As an incident responder, I want incidents and every action decision stored locally, so that the audit history survives a page reload.

#### Acceptance Criteria

1. THE Storage SHALL use only the standard-library `sqlite3` module and SHALL accept a database path as a `Path` or the string `":memory:"`.
2. THE `config.py` module SHALL provide a default database path under the project `data/` directory and a function that returns the `STITCHGUARD_DB_PATH` environment value when it is set and the default otherwise.
3. WHEN `initialize` is called, THE Storage SHALL create the parent directory of a file path, create the `incidents` and `actions` tables if absent, enable foreign keys and set the schema version to 1, and repeated calls SHALL leave existing data unchanged.
4. THE `incidents` table SHALL store `incident_id` as primary key, `severity`, `start_time`, `end_time`, the Incident JSON and a save sequence number.
5. THE `actions` table SHALL store an append-only sequence number as primary key, `action_id`, `incident_id` as a foreign key to `incidents`, `action_type`, `status`, `mode` constrained to `simulation`, `created_at`, `executed_at`, the action JSON, and nullable before-state and after-state JSON.
6. WHEN an Incident is saved, THE Storage SHALL insert it, or replace the stored JSON when the `incident_id` already exists.
7. WHEN an action is recorded, THE Storage SHALL append a new row, so that each status change of the same `action_id` stays in the audit history.
8. THE Storage SHALL return an Incident from `get_incident` and from `list_incidents` (most recently saved first) that equals the Incident that was saved.
9. THE Storage SHALL return audit entries from `list_actions`, optionally filtered by `incident_id`, in insertion order, each holding a `ContainmentAction` equal to the one recorded and the before and after state as JSON-safe mappings.
10. IF an action references an `incident_id` that is not stored, THEN THE Storage SHALL raise a storage error naming the `incident_id`.
11. IF an operation is called before `initialize`, THEN THE Storage SHALL raise a storage error that says to call `initialize`.
12. THE Storage SHALL use parameterized queries only, SHALL be safe to share across Streamlit script threads, and SHALL provide `close` and context-manager support.
13. THE Storage SHALL import only `core.event_schema` from the application and SHALL contain no scoring, correlation, policy or UI logic.

### Requirement 7: Pipeline

**User Story:** As a UI developer, I want one call that returns every analysis result for a scenario, so that the UI holds no detection logic.

#### Acceptance Criteria

1. THE Pipeline SHALL provide `run_scenario(path)` returning a frozen `PipelineResult` with `source_name`, `events`, `issues`, `records_seen`, `alerts`, `report`, `incidents` (Incident_Records), `findings` (Isolated_Findings), `recommendations` and `initial_environment`.
2. THE Pipeline SHALL replay the file with `replay_jsonl`, derive alerts with `detect_drift` for each valid first-seen event, run `correlate_events`, run the Incident_Builder, request recommendations for each Incident, and build the initial Simulated_Environment.
3. IF the scenario file is missing or unreadable, THEN THE Pipeline SHALL return a PipelineResult that holds the file-level issue and empty results, without raising.
4. WHEN a scenario has malformed lines or invalid metric values, THE Pipeline SHALL keep them visible through `issues` and `report.invalid_events` and SHALL analyse the remaining valid events.
5. THE Pipeline SHALL return equal PipelineResults for repeated runs of the same file.
6. THE PipelineResult SHALL provide a Replay_Frame for a cursor N, clamped to `0..len(events)`, that holds the first N events in file order, the Prefix_Result of those N events with its alerts, Incident_Records, Isolated_Findings, recommendations and initial Simulated_Environment, the Replay_Time and the Scenario_Time_Span.
7. THE Replay_Frame SHALL hold as Sutures every Cross_Lane_Link of every Incident_Record and Isolated_Finding of its Prefix_Result, ordered by the later event's `(timestamp, event_id)`.
8. THE PipelineResult SHALL provide lookups of an Incident_Record and of its recommendations by `incident_id`.
9. THE Pipeline SHALL provide an incident export that returns deterministic JSON text (sorted keys) holding the Incident, its Correlation_Result, its evidence events, its alerts, its recommendations, any supplied audit entries and the note "correlated, not proven".
10. WHEN `normal_runtime.jsonl` runs, THE Pipeline SHALL return 15 events, no alerts, no Incidents, no Isolated_Findings and no recommendations.
11. WHEN `cascading_failure.jsonl` runs, THE Pipeline SHALL return 20 events, 40 alerts (the 26 process and network alerts all WARNING, and 5 of the 14 heartbeat alerts CRITICAL) and exactly one CRITICAL Incident `INC-cascade-proc-01-20261201T100000Z` with 20 evidence events covering process, network and heartbeat events, whose Sequence_Steps are ordered process, network, heartbeat, and whose recommendations are `preserve_evidence`, `pause_ingestion` and `isolate_service`.
12. WHEN `isolated_anomaly.jsonl` runs, THE Pipeline SHALL return 15 events, no Incidents, no recommendations and exactly one Isolated_Finding, with severity WARNING and event IDs `("isolated-net-03",)`.
13. THE Pipeline SHALL NOT import Streamlit, Plotly or the Storage.

### Requirement 8: Autopsy command-center shell

**User Story:** As an incident responder, I want a dense command center with deterministic replay controls, so that I can step through a scenario and see the state at each point.

#### Acceptance Criteria

1. THE Autopsy_UI SHALL obtain analysis results only from `run_scenario` and SHALL NOT import `core.baseline_detector`, `core.sliding_window`, `correlate_events`, `build_incidents` or the recommendation function.
2. THE Autopsy_UI SHALL render a header with the product name, a REPLAY mode badge, a scenario select listing the three scenarios, a per-source status for process, network and heartbeat, and a "SIMULATION ONLY" banner.
3. THE Autopsy_UI SHALL provide Step, Reveal all and Reset buttons and an Auto_Play toggle, with the cursor in `st.session_state`: Step reveals the next event, Reveal all reveals all remaining events, and Reset reveals none. Each button changes the cursor only through the Step_Function.
4. WHEN the selected scenario changes, THE Autopsy_UI SHALL set the cursor to reveal all events, turn Auto_Play off, and clear the Session_Simulations, the session action statuses and the latest Simulation_Record, so that the Simulated_Environment equals the scenario's initial environment.
5. THE Autopsy_UI SHALL show the cursor position as "event N of M" and the Replay_Time in UTC, SHALL disable Step, Reveal all and Auto_Play when all events are revealed, and SHALL disable Reset when none are.
6. WHILE Auto_Play is on, THE Autopsy_UI SHALL advance the cursor about every 0.6 seconds from a `st.fragment(run_every=...)` in the UI layer by calling the Step_Function with the step command, SHALL rerun the whole page after each advance, and SHALL turn Auto_Play off once all events are revealed.
7. THE sequence of Replay_Frames shown during Auto_Play SHALL equal the sequence shown by pressing Step repeatedly from the same cursor.
8. WHEN Reset or Reveal all is pressed while Auto_Play is on, THE Autopsy_UI SHALL turn Auto_Play off.
9. THE `core/`, `adapters/` and `database/` modules SHALL contain no timers, sleeps or background threads, and THE `.kiro/steering/architecture.md` document SHALL state that timers are allowed only in the UI layer and only to drive the Step_Function.
10. THE Autopsy_UI SHALL show a KPI row for the current Replay_Frame: events received, sources represented, active alerts, incidents and isolated signals.
11. THE Autopsy_UI SHALL show a live event stream on the left with the source, UTC timestamp, event ID, host, service and process IDs, measurements and an alert badge for each revealed event.
12. THE Autopsy_UI SHALL arrange the Autopsy tab as event stream on the left, Autopsy timeline in the centre and evidence panel on the right, in column ratios 1 : 2 : 1.3, with the playbook below, and SHALL keep "Event records" and "Data quality" tabs, the data-quality tab also listing late events, conflicts and invalid events from the Correlation_Report.
13. THE Autopsy_UI SHALL use the `ui-design.md` tokens (background `#0B0B0F`, surface `#14141C`, 2px borders, hard offset shadows, monospace for IDs, timestamps and values, amber `#FFB020`, orange `#FF6B35`, red `#FF3B4F`, green `#00FF66`) through CSS scoped to `sg-` class names.
14. WHEN a scenario has no valid events or has replay issues, THE Autopsy_UI SHALL show an empty or degraded state message instead of failing.
15. WHEN a session starts, THE Autopsy_UI SHALL select "Cascading Failure" in the scenario select and reveal all of its events, so that Reset followed by Auto_Play replays the escalation.

### Requirement 9: Autopsy timeline

**User Story:** As an incident responder, I want a timeline that stitches correlated events across sources, so that I can see the probable sequence at a glance.

#### Acceptance Criteria

1. THE Autopsy_UI SHALL render the Autopsy timeline as a Plotly figure with three swimlanes in the fixed order process, network, heartbeat, all present even when a lane is empty, and UTC event time on the x-axis.
2. THE Autopsy timeline SHALL show one marker per revealed event, coloured green for no alert, amber for a warning alert and red for a critical alert, and SHALL also distinguish these by marker symbol and legend text.
3. THE Autopsy timeline SHALL draw each Cross_Lane_Link held by the Replay_Frame as a dashed Suture between the two event markers, labelled "Δt +S s" where S is `delta_seconds` with one decimal, so that during playback a Suture appears on the first frame whose Prefix_Result holds its Cross_Lane_Link.
4. THE Autopsy timeline SHALL draw no Suture between events that are not in the same Correlation_Result.
5. THE Autopsy timeline SHALL show the event ID, UTC timestamp, entity IDs, measurements and alert IDs on hover, label both axes with units, and carry the caption "Sutures show correlated evidence, not proven causation."
6. THE Autopsy timeline figure SHALL be built by a function that takes a Replay_Frame and returns a Plotly figure without calling Streamlit.
7. WHEN no events are revealed, THE Autopsy_UI SHALL show an empty-state message instead of the figure.
8. THE Autopsy timeline figure SHALL be 460 pixels tall and SHALL fix its x-axis range to the Scenario_Time_Span with 2 seconds of padding at each end, so that the axis keeps its range while the cursor moves.
9. THE Autopsy timeline SHALL draw each Suture as a 3-pixel dashed `#00FF66` line with four Stitch_Markers at 20%, 40%, 60% and 80% of its length.
10. THE Autopsy timeline SHALL show each Δt label in a monospace font of size 15.

### Requirement 10: Evidence panel

**User Story:** As an incident responder, I want the evidence behind each link in one panel, so that I can judge the correlation myself.

#### Acceptance Criteria

1. WHEN at least one Incident_Record is revealed, THE Autopsy_UI SHALL show an evidence panel with an incident selector, a severity badge with text and colour, `incident_id`, title, window, shared keys, rule IDs, explanations, the Cross_Lane_Links with Δt, and an expander titled "Alerts (N)", collapsed by default, that holds an alert table with alert ID, rule ID, observed value, baseline value and severity, where N is the number of alerts of the selected Incident_Record in the Replay_Frame (40 for the full cascade).
2. THE evidence panel SHALL show the visible note "CORRELATED, NOT PROVEN: shared keys and timing show a candidate relationship, not proof of origin."
3. WHEN only Isolated_Findings are revealed, THE Autopsy_UI SHALL show an amber card titled "ISOLATED SIGNAL, NOT ESCALATED" with the finding event IDs, rule IDs and Isolated_Signal_Text, and SHALL show no incident card, no Correlation_Result explanations and no "CORRELATED, NOT PROVEN" note.
4. WHEN no Incident_Record or Isolated_Finding is revealed, THE Autopsy_UI SHALL show a green "No correlated incident" card that states the cursor position.
5. THE Autopsy_UI SHALL never display "Root Cause Confirmed" or any Forbidden_Wording.
6. THE evidence panel SHALL show each Sequence_Step of the probable sequence with its Incident_Offset as "T+S s", where S is in seconds rounded to one decimal with a trailing ".0" dropped (for the full cascade: T+0 s, T+17 s, T+34 s), computed in the UI from `first_seen` minus the Incident `start_time`.
7. THE `SequenceStep` model SHALL keep `offset_seconds` as the offset from the previous step.

### Requirement 11: Playbook panel

**User Story:** As an incident responder, I want to approve, simulate and audit a recommended action from the console, so that I can rehearse a response with a record of what I did.

#### Acceptance Criteria

1. WHEN an Incident_Record is selected, THE Autopsy_UI SHALL show each recommended action with its action type, Policy_Rule ID, rationale, status and a "SIMULATION ONLY" label.
2. THE Autopsy_UI SHALL show an operator name input with the default "local-operator", and an "Approve & simulate" button and a "Reject" button for each `proposed` action.
3. WHEN "Approve & simulate" is clicked, THE Autopsy_UI SHALL call the approve-and-simulate operation with the current Simulated_Environment (14.11), the Replay_Time as execution time and the UTC wall clock as decision time, save the Prefix_Result Incident, record the approved action and the simulated action with before and after state, and only then add the simulated action to the Session_Simulations and update the session action status in `st.session_state`.
4. WHEN "Reject" is clicked, THE Autopsy_UI SHALL apply a rejecting Approval_Decision, save the Incident and record the rejected action, and SHALL leave the Simulated_Environment unchanged.
5. THE Autopsy_UI SHALL simulate only inside a button click handler, so that a rerun without a click never simulates.
6. WHEN an action has been simulated or rejected in the session, THE Autopsy_UI SHALL show its final status instead of its buttons.
7. THE Autopsy_UI SHALL show a before-and-after table of the target service state, ingestion flag and evidence flag for the latest Simulation_Record.
8. THE Autopsy_UI SHALL show an audit history table from Storage for the selected Incident with the columns sequence, status, action ID, action type, actor, execution time and outcome, in that order, so that the `approved` and `simulated` rows of one approval are told apart next to their sequence numbers.
9. THE Autopsy_UI SHALL offer an "Export incident JSON" download of the Pipeline incident export for the Replay_Frame's Prefix_Result, including the audit history, named `{incident_id}.json`.
10. IF a Storage operation fails, THEN THE Autopsy_UI SHALL show the error and SHALL leave the Session_Simulations, the session action statuses and therefore the Simulated_Environment unchanged.

### Requirement 12: MCP server (droppable)

**User Story:** As a developer using Kiro, I want StitchGuard analysis exposed as MCP tools, so that I can query scenarios and incidents from chat.

#### Acceptance Criteria

1. THE MCP_Server SHALL use `FastMCP` from the official `mcp` Python SDK, register the server name "stitchguard" and run over stdio both when started with `python -m mcp_server.stitchguard_mcp` from the workspace root and when started by the absolute path of `stitchguard_mcp.py` from any working directory.
2. THE MCP_Server SHALL locate the repository root from its own `__file__`, add it to the front of `sys.path` only when it is missing, and resolve every scenario path from that root, never from the working directory.
3. THE MCP_Server SHALL expose the tools `list_scenarios`, `analyze_scenario`, `get_incident` and `explain_link`, each returning JSON-safe data.
4. THE MCP_Server SHALL resolve a scenario argument only against the configured scenario names and file stems, and IF the argument matches none, THEN it SHALL raise an error listing the valid names and SHALL NOT open any other path.
5. THE `list_scenarios` tool SHALL return each scenario's name, file stem and description.
6. THE `analyze_scenario` tool SHALL return the event, alert, issue, Incident, Isolated_Finding and recommendation counts and a summary of each Incident and Isolated_Finding.
7. THE `get_incident` tool SHALL return the Pipeline incident export for the given scenario and `incident_id`, and SHALL raise an error naming the ID when it does not exist.
8. WHEN `explain_link` receives two event IDs of the same HIGH or CRITICAL Correlation_Result, THE MCP_Server SHALL return `linked` true, the `group_id`, the `incident_id`, the shared keys, the absolute Δt in seconds and an explanation containing "correlated, not proven".
9. WHEN `explain_link` receives two event IDs of the same WARNING Correlation_Result, THE MCP_Server SHALL return `linked` true, the `group_id`, the `finding_id`, the shared keys, the absolute Δt in seconds and the finding's Isolated_Signal_Text, with no "correlated" wording.
10. WHEN `explain_link` receives two known event IDs that are not in the same Correlation_Result, THE MCP_Server SHALL return `linked` false and a reason, and IF an event ID is unknown, THEN it SHALL raise an error naming the ID.
11. THE MCP_Server SHALL be read-only: it SHALL obtain results only from `run_scenario`, SHALL offer no approval or simulation tool and SHALL not write to Storage.
12. THE workspace file `.kiro/settings/mcp.json` SHALL register the server as "stitchguard" with command `python` and arguments `-m mcp_server.stitchguard_mcp`.
13. No module outside `mcp_server/` and its tests SHALL import `mcp_server` or `mcp`, so that dropping this requirement leaves the rest of the feature working.

### Requirement 13: Verification

**User Story:** As a maintainer, I want the new behaviour covered by unit, property and UI smoke tests, so that regressions show up in CI.

#### Acceptance Criteria

1. THE test suite SHALL include unit tests for the Incident_Builder, the Policy_Engine and the Storage, and integration tests for the three scenarios through the Pipeline.
2. THE test suite SHALL include a Hypothesis property test, with `max_examples=50`, showing that an AST scanner flags every generated form of Host_API import or call and that the Policy_Engine module has no finding.
3. THE test suite SHALL include a Hypothesis property test, with `max_examples=50`, showing that no action is simulated without an approving Approval_Decision and that a refused simulation leaves the Simulated_Environment unchanged.
4. THE test suite SHALL include a Hypothesis property test, with `max_examples=50`, showing that every Incident built from generated events has two or more evidence event IDs, a title and explanation with no Forbidden_Wording, and the Dominant_Service as `service_id`, and that every Isolated_Finding explanation is the Isolated_Signal_Text with no "correlated" wording.
5. THE test suite SHALL include a Hypothesis property test, with `max_examples=50`, showing that Incidents and actions survive a Storage round trip unchanged.
6. THE test suite SHALL include a Streamlit `AppTest` smoke test that runs each of the three scenarios with an in-memory database and asserts no exception and the expected incident, isolated-signal or no-incident card.
7. THE test suite SHALL include a static test that the UI and `app.py` do not import detection, correlation or incident-construction functions, and that `core/`, `adapters/` and `database/` import no `time`, `sched` or `asyncio` module and call no `sleep`, with `threading` allowed only in `database/storage.py` for `threading.Lock`.
8. THE test suite SHALL include a unit test that the `isolated_anomaly.jsonl` finding explanation equals "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat evidence. Not escalated." and contains no "correlated" wording.
9. THE test suite SHALL include unit tests showing that a two-service incident takes the service with more evidence events as `service_id`, that a tie takes the alphabetically first service, and that the explanation names both services.
10. THE test suite SHALL include unit tests showing that the Auto_Play tick sequence equals repeated Step calls and stops at the end, and that for `cascading_failure.jsonl` the frame at cursor 6 holds no Suture, a WARNING Isolated_Finding and no Incident, the frame at cursor 7 holds one Suture and a HIGH Incident, the frame at cursor 14 holds two Sutures and a CRITICAL Incident, and the frame at cursor 20 holds two Sutures and the CRITICAL Incident.
11. WHEN the MCP requirement is implemented, THE test suite SHALL include tests that call each MCP tool and assert its output and its unknown-input errors, and a test that loads `stitchguard_mcp.py` by absolute path with `runpy.run_path` and finds the four tools registered.
12. THE existing tests SHALL keep passing, and `ruff check .` and `pytest -q` SHALL pass in CI. Tests that encode the replaced reveal rule (records filtered from the full-scenario result) or the old Cascade_Fixture alert severities SHALL be rewritten to the criteria of Requirement 14.
13. THE test suite SHALL include a Hypothesis property test, with `max_examples=50`, showing that for generated event sequences and every cursor N, the Replay_Frame at N holds the same alerts, Incident_Records, Isolated_Findings and Sutures as a fresh Pipeline analysis of the first N events.
14. THE test suite SHALL include unit tests of the Cascade_Fixture facts: every process and network alert is WARNING, the heartbeat metric values are unchanged, and the frame severity is WARNING finding for cursors 1 to 6, HIGH Incident for 7 to 13 and CRITICAL Incident for 14 to 20, with a stable `incident_id`.
15. THE test suite SHALL include unit or `AppTest` tests for the timeline height, fixed x-axis range, Suture width, colour and Stitch_Markers, the Δt label font size, the T+ offsets, the "Alerts (N)" expander, the "Approve & simulate" label, the audit-history column order, Reset clearing the Session_Simulations, approvals persisting across escalation, and the default "Cascading Failure" selection.

### Requirement 14: Live escalation during replay

**User Story:** As an incident responder, I want each replay step to show the analysis of only the events revealed so far, so that I can watch a single-source signal grow into a HIGH and then a CRITICAL incident.

#### Acceptance Criteria

1. WHEN a Replay_Frame for cursor N is requested, THE Pipeline SHALL compute its Prefix_Result by running alert derivation, `correlate_events`, the Incident_Builder, recommendations and the initial Simulated_Environment on the first N events in file order, with the correlation window of the full run.
2. THE Pipeline SHALL take only the Scenario_Time_Span from events after the cursor.
3. THE Pipeline SHALL return equal Replay_Frames for equal events and cursors, SHALL read no clock, and SHALL hold no cache or other module-level mutable state for frames.
4. THE Autopsy_UI SHALL cache each Replay_Frame per scenario path and cursor with `st.cache_data`.
5. THE Autopsy_UI SHALL render the KPI row, event stream, Autopsy timeline, evidence panel and playbook of one script run from the same Replay_Frame.
6. THE Cascade_Fixture SHALL hold process events with `cpu_pct` from 60 to 84 and `spawn_count` from 5 to 9, and network events with `connection_count` from 20 to 39 and `bytes_out` from 250000 to 799999, so that under `DEFAULT_BASELINE_RULES` each process and network event raises two WARNING alerts and no CRITICAL alert.
7. THE Cascade_Fixture SHALL keep its 20 event IDs, file order, timestamps, entity keys and heartbeat metric values unchanged.
8. WHILE the Cascade_Fixture cursor is from 1 to 6, THE Pipeline SHALL return a Replay_Frame holding exactly one Isolated_Finding `FND-cascade-proc-01-20261201T100000Z`, no Incident_Record and no recommendation.
9. WHILE the Cascade_Fixture cursor is from 7 to 13, THE Pipeline SHALL return a Replay_Frame holding exactly one HIGH Incident `INC-cascade-proc-01-20261201T100000Z`, no Isolated_Finding, and the recommendations `preserve_evidence` and `pause_ingestion`.
10. WHILE the Cascade_Fixture cursor is from 14 to 20, THE Pipeline SHALL return a Replay_Frame holding exactly one CRITICAL Incident `INC-cascade-proc-01-20261201T100000Z`, no Isolated_Finding, and the recommendations `preserve_evidence`, `pause_ingestion` and `isolate_service`.
11. THE Autopsy_UI SHALL use as the current Simulated_Environment the Replay_Frame's initial Simulated_Environment with the effects of the Session_Simulations re-applied in simulation order.
12. THE Policy_Engine SHALL provide a pure operation that re-applies the effects of a sequence of `simulated` actions to a Simulated_Environment with the effect table of 4.8, and that leaves the environment unchanged for an action whose target entry is absent.
13. IF the re-apply operation receives an action whose status is not `simulated`, THEN THE Policy_Engine SHALL raise the approval-required error naming the `action_id`.
14. WHEN an Incident escalates between Replay_Frames, THE Autopsy_UI SHALL keep each session action status by `action_id`, so that an action simulated or rejected while the Incident is HIGH shows its final status without buttons after the Incident becomes CRITICAL, and only actions first recommended at the new severity show as `proposed`.
15. WHEN Reset is pressed, THE Autopsy_UI SHALL clear the Session_Simulations, the session action statuses and the latest Simulation_Record, and SHALL keep every Storage audit row.
16. WHEN an action is approved or rejected, THE Autopsy_UI SHALL save the Incident as it stands in the current Prefix_Result, so that a later decision on the escalated Incident replaces the stored Incident JSON while earlier audit rows stay.
17. WHILE the `isolated_anomaly.jsonl` cursor is from 8 to 15, THE Pipeline SHALL return a Replay_Frame holding exactly one Isolated_Finding `FND-isolated-net-03-20261201T100028Z` and no Incident_Record, and below cursor 8 no Isolated_Finding.
18. THE MCP_Server SHALL keep reporting full-scenario results only, through `run_scenario`.
