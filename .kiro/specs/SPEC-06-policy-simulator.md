# SPEC-06 — Safe Containment Policy Simulator

## Objective

Provide explainable response recommendations and an auditable, application-only containment simulation with no host-side enforcement.

## Requirements (EARS)

- **SG-06.1:** WHEN a correlated incident is available, THE SYSTEM SHALL return a recommendation linked to that incident and its evidence.
- **SG-06.2:** WHEN a user requests a simulated action, THE SYSTEM SHALL require explicit confirmation in the UI before recording the simulation.
- **SG-06.3:** WHEN an action is simulated, THE SYSTEM SHALL create a `ContainmentAction` in simulation mode with actor, timestamp, rationale, outcome, and audit details.
- **SG-06.4:** WHEN a simulated action completes, THE SYSTEM SHALL label its result as simulated and SHALL NOT claim that the host or service was changed.
- **SG-06.5:** WHEN any policy path is evaluated, THE SYSTEM SHALL not execute operating-system commands or mutate firewall, routing, service, or process state.
- **SG-06.6:** WHEN an action is denied or not approved, THE SYSTEM SHALL preserve that state in the audit history.

## Acceptance criteria

- [ ] Policy engine returns recommendations without executing them.
- [ ] Explicit user confirmation is required to create a simulated completion.
- [ ] Every action has an audit record tied to the incident.
- [ ] All action models declare `mode="simulation"`.
- [ ] No executable command field is part of the action contract.
- [ ] UI clearly labels the feature "SIMULATION ONLY."
- [ ] Tests demonstrate no calls to destructive host APIs.

## Architecture and data flow

`policy_engine.py` evaluates incident metadata and returns a recommendation. The UI collects confirmation. The simulator changes only application state and returns a validated `ContainmentAction`. `database/storage.py` may persist the action and audit details. No shell, subprocess, operating-system signal, firewall, or privileged API is permitted.

## Tasks

- [ ] Define recommendation and action transition rules.
- [ ] Enforce simulation-only mode in the Pydantic model.
- [ ] Implement explicit confirmation flow in the UI.
- [ ] Record actor, rationale, timestamps, outcome, and incident reference.
- [ ] Add audit-history display and export.
- [ ] Add security tests for prohibited execution paths.
- [ ] Document simulation limitations in the UI and README.

## Test plan

- Recommendation generation has no side effect.
- No action is simulated before user confirmation.
- A completed action is marked simulated and has audit metadata.
- A denied action remains auditable.
- Action has no host command or process-termination field.
- Static/source tests reject prohibited destructive APIs and subprocess imports.
