# Architecture Steering — StitchGuard

## Architectural style

Use a small modular Python application with explicit dependency direction. The Streamlit entry point composes modules; it does not own business rules. Core logic is deterministic and testable without Streamlit, a database, network access, or host privileges.

## Authoritative module boundaries

### `adapters/` — input edges

- `process_adapter.py`: translate an explicitly scoped local process observation into source payloads; do not decide incident severity.
- `network_adapter.py`: translate network observations into source payloads; do not correlate them.
- `heartbeat_adapter.py`: translate service-health observations into source payloads.
- `replay_adapter.py`: load JSONL fixtures and yield raw event dictionaries in deterministic file order.
- Adapters may read their declared input source. They must not import Streamlit, write to SQLite, or implement correlation policy.

### `core/` — domain and deterministic logic

- `event_schema.py`: Pydantic v2 domain contracts and enums.
- `event_normalizer.py`: validate/normalize adapter payloads into `NormalizedEvent`.
- `baseline_detector.py`: calculate drift alerts from configured measurements and baseline data.
- `sliding_window.py`: maintain event-time bounded windows with explicit boundary semantics.
- `correlation_engine.py`: evaluate alerts/events against entity-link and cross-source rules.
- `incident_builder.py`: construct an evidence-linked `CorrelatedIncident` from correlation results.
- `policy_engine.py`: recommend and simulate application-level `ContainmentAction` records.
- Core modules may depend on other core contracts. They must not import Streamlit or call database APIs.

### `database/` — persistence edge

- `storage.py`: own SQLite schema, connection lifecycle, and persistence/query operations.
- Database code accepts and returns domain models or primitive serialized forms.
- It must not contain scoring, correlation, or UI logic.

### `ui/` — presentation edge

- `dashboard.py`: render the high-level command center.
- `incident_timeline.py`: render ordered events and evidence links.
- `evidence_panel.py`: explain linked observations and rule outputs.
- `playbook_panel.py`: collect explicit user intent and display simulated actions.
- UI modules call domain services and storage interfaces; they do not duplicate policy decisions.

### Root composition

- `config.py`: immutable application defaults and paths.
- `app.py`: Streamlit bootstrap, navigation, and dependency composition only.
- `scenarios/`: synthetic, version-controlled JSONL fixtures.
- `tests/`: verification of contracts and module behaviour.

## Dependency direction

```text
app.py
  ├── ui/
  │    ├── core/
  │    └── database/ (through storage interface)
  ├── adapters/ ──> core/event_schema.py
  └── core/
       └── event_schema.py

database/ ──> core/event_schema.py
tests/ ──> any module under test
```

No reverse dependency is allowed from core, adapters, or database into UI. Avoid circular imports. Use dependency injection for clocks, paths, and persistence where needed.

## Data flow

1. An adapter produces a raw mapping or replay record.
2. The normalizer validates the mapping into a UTC-aware `NormalizedEvent`.
3. Drift detection produces zero or more `DriftAlert` values.
4. The event-time window exposes relevant observations and alerts.
5. Correlation policy links only observations sharing an allowed host/service/process relationship and satisfying the configured source and window conditions.
6. Incident construction records evidence IDs and a human-readable explanation.
7. Policy evaluation returns a recommendation; the simulator records an audited state transition.
8. UI renders domain state; persistence stores completed incident/action snapshots when enabled.

## Design constraints

- Prefer standard-library functionality and the declared requirements.
- No external APIs, remote data collection, or secret configuration in replay mode.
- No background threads or timers in `core/`, `adapters/` or `database/`. A UI-layer timer (for example `st.fragment(run_every=...)` in `ui/` or `app.py`) is allowed only to trigger the same deterministic step function a user can press; it must never change what a step reveals.
- Keep event-time and processing-time concepts separate.
- Do not store mutable global application state in core modules.
- Keep domain types serializable and independent from Streamlit.

## Extension policy

A new source requires a dedicated adapter, a documented source mapping, contract tests, and a scenario or fixture that demonstrates its value. A new detector or correlation rule requires acceptance criteria and tests for both positive and negative cases.
