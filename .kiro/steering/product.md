# Product Steering — StitchGuard

## Vision

StitchGuard is a local-first runtime incident investigation workbench. It connects process, network, and service-health observations into a single evidence-backed view so an engineer can investigate a sequence of suspicious runtime behaviour without manually reconciling independent tools.

The product is judged by the quality of its end-to-end workflow: collect or replay signals, normalize them, detect drift, correlate evidence, reconstruct an incident, and rehearse a safe response.

## Primary user and job to be done

**Primary user:** An application/platform engineer or incident responder investigating a degraded or suspicious service.

**Job:** "Show me which runtime observations are related, why the system linked them, what evidence supports the assessment, and what safe response I can rehearse."

## Frankenstein five-stage pipeline

1. **Collect:** Accept process, network, and heartbeat observations through independent adapters. Deterministic JSONL replay is the primary and fully supported foundation path.
2. **Normalize:** Convert source payloads into the Pydantic v2 `NormalizedEvent` contract with mandatory host, service, and process linking keys.
3. **Detect and correlate:** Evaluate configured baselines and rules in bounded event-time windows. Require a meaningful entity relationship in addition to temporal proximity.
4. **Reconstruct:** Build an incident record with evidence event IDs, triggering alerts, timestamps, severity, and an explicit explanation of the links.
5. **Recommend and simulate:** Present an application-level playbook. A simulation is recorded in an audit trail and must never change the host.

## Product principles

- **Evidence before narrative:** Every incident claim must link to event IDs and triggered rules.
- **Explainability over mystique:** Show the rule, window, shared identifiers, measurements, and threshold responsible for a result.
- **Determinism first:** A fixture replay must produce the same event order and result on every run.
- **Fail visibly:** Invalid data, missing entity mappings, and unavailable sources must be surfaced as data-quality or degraded-source states.
- **Human control:** Recommendations are inspectable. Simulated actions require an explicit user interaction and remain reversible application state.
- **Offline by default:** Core replay and inspection must not call external APIs or require credentials.

## Evidence, correlation, and causation

The application must distinguish four levels:

1. **Observed fact:** A validated event was received with its timestamp, source, identifiers, and measurements.
2. **Rule output:** A detector evaluated a configured condition and produced an alert.
3. **Correlated evidence:** The correlation policy linked observations using entity keys and a time window.
4. **Causal hypothesis:** An explanatory interpretation that may help an investigator.

A temporal sequence is not proof of root cause. The UI and exported incident must use wording such as "correlated evidence," "probable sequence," or "candidate relationship." Do not label the first linked event as the confirmed root cause unless independent causal evidence exists.

## Initial product scope

- Three source types: process, network, heartbeat.
- Deterministic JSONL scenario replay.
- UTC event-time processing.
- Configurable sliding-window correlation; default demonstration window is 60 seconds.
- Drift alerts with severity and explainable measurements.
- Incident records with supporting event identifiers.
- Incident timeline and evidence inspection.
- Simulation-only containment actions with audit details.
- Local SQLite persistence when the persistence spec is implemented.

## Non-goals

- Production SIEM or endpoint detection replacement.
- Kernel instrumentation or custom eBPF in the initial build.
- Distributed agents, remote fleet management, or cloud ingestion.
- Automatic process termination, firewall changes, route changes, or host remediation.
- Autonomous AI root-cause claims.
- External API, LLM, identity, or telemetry-service dependencies.
- Using data or implementation artefacts from unrelated earlier repositories.

## Definition of a successful demonstration

A user can launch the app without credentials, select one of three committed scenarios, inspect normalized source events, and see the expected result:
- Normal runtime: no incident escalation.
- Cascading failure: one multi-source incident with process, network, and heartbeat evidence linked within 60 seconds.
- Isolated anomaly: a warning for one network spike, never a critical multi-source incident.

The user can inspect why an incident was built and simulate a containment playbook. The simulation is recorded but does not affect the operating system.
