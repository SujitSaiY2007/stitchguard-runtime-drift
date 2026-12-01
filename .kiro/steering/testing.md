# Testing Standards — StitchGuard

## Test layers

1. **Unit tests:** Validate individual contracts, normalizers, detectors, window boundaries, correlation rules, incident construction, and simulation state transitions.
2. **Integration tests:** Exercise replay → normalization → detection → correlation → incident construction without Streamlit or external services.
3. **Property-based tests:** Use Hypothesis to verify invariants over generated events, timestamps, IDs, and duplicate/order conditions.
4. **UI smoke checks:** Verify the Streamlit entry point imports and scenario data can be rendered without invoking unimplemented engine modules.
5. **CI checks:** Run `ruff check .` and `pytest -q` on every push and pull request.

## Required invariants

- A `NormalizedEvent` always has non-empty host, service, and process keys.
- Naive and non-UTC event timestamps are rejected at the normalized boundary.
- A duplicate event ID is not counted twice in a correlation result.
- Events outside the configured time window are not correlated.
- Events from different hosts cannot be linked solely because their timestamps are close.
- A network-only anomaly cannot be elevated to a critical multi-source incident.
- The cascading-failure fixture links process, network, and heartbeat evidence only when explicit entity links and window conditions are satisfied.
- Replay of the same fixture produces the same event IDs, ordering, and deterministic domain output.
- A simulation action has mode `simulation`, an audit trail, and no host-side effect.
- Missing or invalid source data is surfaced and never silently fabricated.

## Fixture expectations

- Normal runtime: 15 events and no incident escalation.
- Cascading failure: 20 events; process burst precedes outbound network spike and heartbeat failure; linked evidence fits within 60 seconds.
- Isolated anomaly: 15 events; one abnormal network observation with normal process and heartbeat activity; warning only.

## Test quality

- Test both positive and negative correlation cases.
- Prefer injected time and explicit fixture timestamps to sleeps.
- Avoid network access, host privileges, real subprocesses, and destructive actions.
- Keep tests repeatable and small enough for CI.
- Hypothesis tests should use bounded strategies and meaningful examples; do not suppress failing examples or use flaky deadlines.
