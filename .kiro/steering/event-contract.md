# Event Contract Steering — Pydantic v2

## Contract owner

`core/event_schema.py` is the single source of truth for normalized event and incident models. Adapters may have source-specific dictionaries, but they must normalize into the central domain contract before detection or correlation.

## Runtime baseline

- Python 3.11 or newer.
- Pydantic v2 APIs only (`ConfigDict`, `field_validator`, `model_validator`, `Field`).
- Reject unknown fields unless a model explicitly documents an extension mapping.
- Strip surrounding whitespace from identifiers and reject empty identifiers.
- Avoid unvalidated `Any` in public domain models.

## NormalizedEvent contract

Every event MUST contain:
- `event_id`: stable, non-empty string unique within the replay stream.
- `event_type`: one of `process`, `network`, `heartbeat`.
- `source`: non-empty adapter/source identifier.
- `timestamp`: timezone-aware ISO-8601 datetime normalized to UTC.
- `host_id`: mandatory host correlation key.
- `service_id`: mandatory service correlation key.
- `process_id`: mandatory process correlation key.
- `metrics`: mapping of measurement names to JSON-safe scalar values.
- `attributes`: mapping for source context and descriptive metadata.

All three correlation keys are mandatory for every event type. If an adapter cannot establish a key, it must surface a mapping/data-quality error rather than inventing a value such as "unknown" and accidentally joining unrelated entities.

## Timestamp requirements

- Inputs use ISO-8601 timestamps with an explicit UTC designator or zero-offset.
- Naive datetimes are invalid.
- Non-zero offsets are rejected at the contract boundary; adapters normalize source times to UTC before model validation.
- Serialize datetimes as ISO-8601 UTC (normally ending in `Z`).
- Compare UTC-aware datetimes only.

## Domain model requirements

- `DriftAlert` carries severity, rule identity, measured/baseline values, deviation score, event IDs, and entity keys.
- `CorrelatedIncident` carries status/severity, a bounded start/end time, mandatory entity keys, evidence event IDs, alert IDs, a correlation-window value, and an explanation.
- `ContainmentAction` is explicitly `simulation` mode and contains an audit identity, request/outcome details, and timestamps. It must not contain an executable shell command or host mutation payload.

## Serialization and compatibility

- Use `model_validate`, `model_dump`, and `model_dump_json` as appropriate.
- Preserve deterministic list ordering where order is meaningful.
- Keep event IDs stable through normalization and incident export.
- Schema changes require spec updates and contract tests in the same change.
- Do not silently coerce malformed identifiers or missing timestamp offsets.

## Error handling

Validation failures should identify the invalid field and source record. A single malformed replay line must be reported with its line number; behaviour for continuing or stopping must be explicit in the replay spec. Never hide a failed validation by dropping the event silently.
