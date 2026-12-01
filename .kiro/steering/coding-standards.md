# Coding Standards — StitchGuard

## Python baseline

- Target Python 3.11+.
- Use four-space indentation and UTF-8 source files.
- Use Ruff for linting; `ruff check .` must pass.
- Keep imports explicit and organized.
- Use type annotations on public functions, methods, and meaningful module-level data.
- Prefer immutable data and small, single-responsibility functions.

## Type discipline

- Use concrete collection annotations such as `list[NormalizedEvent]`, `Sequence[str]`, and `Mapping[str, object]`.
- Use Pydantic models at external/data-contract boundaries.
- Avoid `Any`; when unavoidable at an untrusted JSON boundary, narrow it immediately.
- Use enums or Literal types for finite states.
- Make optional values explicit with `| None`.

## Functions and modules

- Keep adapters limited to acquisition and source translation.
- Keep core functions deterministic; inject clocks, thresholds, and dependencies.
- Avoid module-level mutable state.
- Use explicit exceptions for malformed inputs and violated invariants.
- Do not catch broad exceptions unless the layer can add context and re-raise or present a controlled error.

## Documentation

- Add concise docstrings to public modules, classes, and functions.
- Explain non-obvious policy decisions and event-window boundaries.
- Document units for metrics and time values.
- Comments should explain intent and constraints, not restate code.

## Error messages and logging

- Include source, event ID, or line number when available.
- Do not log secrets or personal information.
- Use deterministic messages in tests; do not include current wall-clock time unless a clock is injected.

## UI standards

- UI code must render domain state rather than calculate correlation or severity.
- Keep rendering functions small and avoid expensive work on every Streamlit rerun.
- Do not put credentials or secrets in source control.

## Safety

- Never add process termination, subprocess execution, shell/system calls, firewall mutation, route mutation, or privileged host actions.
- Policy code is application-level simulation only.
