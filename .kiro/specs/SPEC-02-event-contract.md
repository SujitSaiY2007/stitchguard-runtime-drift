# SPEC-02 — Normalized Event Contract and Validation

## Objective

Define a strict, versionable Pydantic v2 event contract that allows independent telemetry sources to contribute comparable observations.

## Requirements (EARS)

- **SG-02.1:** WHEN a source payload is normalized, THE SYSTEM SHALL produce a valid `NormalizedEvent` or a field-specific validation error.
- **SG-02.2:** WHEN an event is accepted, THE SYSTEM SHALL require non-empty `host_id`, `service_id`, and `process_id` values.
- **SG-02.3:** WHEN an event timestamp is validated, THE SYSTEM SHALL reject naive datetimes and non-zero UTC offsets and retain a UTC-aware value.
- **SG-02.4:** WHEN an event is serialized, THE SYSTEM SHALL preserve its stable event ID, source type, UTC timestamp, linking keys, metrics, and attributes.
- **SG-02.5:** WHEN an unknown top-level field is supplied, THE SYSTEM SHALL reject it rather than silently discard it.
- **SG-02.6:** WHEN domain alerts, incidents, or actions are constructed, THE SYSTEM SHALL validate their finite severity/status values and required evidence/audit fields.

## Acceptance criteria

- [ ] Pydantic v2 models exist for `NormalizedEvent`, `DriftAlert`, `CorrelatedIncident`, and `ContainmentAction`.
- [ ] All normalized event models require all three linking keys.
- [ ] UTC-aware ISO-8601 timestamps are accepted and normalized.
- [ ] Naive and non-UTC timestamps are rejected.
- [ ] Extra fields are forbidden on domain contracts.
- [ ] Metrics and attributes contain JSON-safe scalar values.
- [ ] A containment model can represent simulation only and cannot carry an executable command.

## Architecture and data flow

Adapters produce raw mappings. `core/event_normalizer.py` maps them into the central models in `core/event_schema.py`. Detector, correlation, incident, database, and UI modules exchange typed models rather than maintaining competing dictionaries. The schema module must not import adapters, database, or Streamlit.

## Tasks

- [ ] Define enums for source/event type, severity, incident status, and action status.
- [ ] Implement constrained event identifiers and mandatory entity keys.
- [ ] Implement strict UTC timestamp validation.
- [ ] Define alert, incident, and action models with cross-field validation.
- [ ] Add deterministic JSON serialization examples.
- [ ] Add unit and Hypothesis property tests for schema invariants.

## Test plan

- Valid process, network, and heartbeat events pass.
- Empty IDs, missing linking keys, unknown fields, and malformed metrics fail.
- Naive and non-zero-offset timestamps fail.
- UTC timestamps serialize consistently.
- Incident end time cannot precede start time.
- A simulated containment record contains audit metadata and no host command field.
