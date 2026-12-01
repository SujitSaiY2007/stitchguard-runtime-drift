# Security and Safety Steering — Simulation Only

## Hard boundary

StitchGuard is an investigation and response-rehearsal application. It is not an enforcement agent. Every containment action is a simulated application-level record.

## Prohibited operations

Do not add or call:
- `os.kill` or other APIs that terminate or signal operating-system processes.
- `subprocess` module execution, `os.system`, shell execution, or command runners.
- Firewall, packet-filter, route, DNS, kernel, service-manager, or host policy mutation.
- Privileged operations, service restarts, file deletion, or host isolation.
- Remote command execution or API calls to external security products.

A future requirement that appears to need one of these capabilities must be rejected or redesigned as a simulation. Do not implement a "disabled by default" real-enforcement pathway.

## Safe playbook model

A playbook may:
- Describe a recommended containment step.
- Ask for an explicit user confirmation.
- Transition an in-app action state such as proposed → approved → simulated.
- Record actor, timestamp, rationale, simulated outcome, and incident ID.
- Export an audit record.

A playbook must not:
- Execute an operating-system command.
- Change the actual host or service.
- Claim that a process, connection, host, or firewall was really contained.
- Mark a simulated action as a real remediation success.

## Data handling

- Synthetic fixtures contain no secrets or personal data.
- Do not collect environment variables, tokens, or unrelated host metadata.
- Local persistence must store only the minimum event and audit fields needed for the demo.
- Errors and logs must not expose secrets.
- Replay mode must not make network requests.

## Review and verification

Any policy or adapter change requires security review and tests asserting simulation-only semantics. Keep the no-destructive-action boundary visible in documentation and UI labels.
