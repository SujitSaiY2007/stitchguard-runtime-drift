# SPEC-03 — Telemetry Adapters and Deterministic Replay

## Objective

Provide three source adapters and a deterministic JSONL replay path, with replay as the primary application and CI demonstration mode.

## Requirements (EARS)

- **SG-03.1:** WHEN a JSONL scenario is selected, THE SYSTEM SHALL read records in file order and retain each stable event ID.
- **SG-03.2:** WHEN a JSONL line is malformed, THE SYSTEM SHALL report the file and line number and follow an explicit fail-fast or controlled-skip policy.
- **SG-03.3:** WHEN process, network, or heartbeat input is received, THE SYSTEM SHALL identify its source type before normalization.
- **SG-03.4:** WHEN a source adapter cannot map a mandatory entity key, THE SYSTEM SHALL return a data-quality error instead of inventing an identifier.
- **SG-03.5:** WHEN a replay is repeated against the same fixture, THE SYSTEM SHALL produce the same event order and payload values.
- **SG-03.6:** WHEN replay mode is active, THE SYSTEM SHALL not require network access, API credentials, or host privileges.

## Acceptance criteria

- [ ] Dedicated process, network, heartbeat, and replay adapter modules exist.
- [ ] All adapters have typed interfaces and documented responsibilities.
- [ ] All three fixture files parse and contain the documented number of events.
- [ ] Replaying a fixture twice yields equivalent normalized records.
- [ ] Malformed JSONL is surfaced with line context.
- [ ] No adapter writes directly to SQLite or imports Streamlit.

## Architecture and data flow

Adapters are the only source-specific boundary. Replay yields raw JSON mappings from `scenarios/`; live local adapters, if implemented, emit the same raw mapping contract. The normalizer is the single route into `NormalizedEvent`. No adapter decides severity or incident relationships.

## Tasks

- [ ] Define adapter Protocols or typed callable interfaces.
- [ ] Implement deterministic JSONL iteration with line diagnostics.
- [ ] Implement process observation mapping with explicit entity context.
- [ ] Implement network observation mapping with explicit entity context.
- [ ] Implement heartbeat observation mapping with explicit service/process context.
- [ ] Add fixture validation and replay repeatability tests.
- [ ] Document source mapping limitations and degraded-source behaviour.

## Test plan

- Verify record count, order, and IDs for each fixture.
- Verify deterministic replay across repeated loads.
- Verify malformed lines report the correct line number.
- Verify missing mandatory entity keys fail visibly.
- Verify adapters do not require secrets or external endpoints.
