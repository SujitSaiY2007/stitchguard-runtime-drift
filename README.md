# StitchGuard

**Cross-Layer Runtime Incident Reconstruction & Safe Policy Response**

StitchGuard turns disconnected process, network, and service-health observations into evidence-linked incident timelines. It is designed to help an engineer understand how several runtime signals may be related, inspect the supporting evidence, and rehearse a containment response without changing the host operating system.

> **Project status:** Architectural foundation and deterministic demonstration scaffold. The ingestion, correlation, incident-building, and policy modules are deliberately separated so they can be implemented and verified against the Kiro specifications in small steps.

## 1. Problem

Runtime incidents rarely appear as one unmistakable failure. Process activity, network behaviour, and service heartbeats are often observed by separate tools. An engineer must manually reconcile timestamps, identifiers, and context to understand whether isolated warnings are part of a larger event.

StitchGuard focuses on that investigation gap. It brings multiple signal types into one event contract and provides a place to correlate evidence without claiming that temporal proximity proves causation.

## 2. Proposed solution

The application is designed around a five-stage pipeline:

1. **Collect** process, network, and heartbeat events (or replay deterministic local JSONL traces).
2. **Normalize** source-specific payloads into a validated event contract.
3. **Detect and correlate** deviations within bounded event-time windows and shared entity relationships.
4. **Reconstruct** an incident with its supporting events, triggered rules, and explainable links.
5. **Recommend and simulate** an auditable response playbook without executing destructive host actions.

The initial product is local-first and requires no external API, model key, telemetry account, or special hardware.

## 3. Frankenstein architecture

The Frankenstein integration is intentional: independent runtime signal sources become more useful when their events share one contract and are examined together.

```mermaid
flowchart TD
    P[Process adapter] --> N[Event normalizer]
    W[Network adapter] --> N
    H[Heartbeat adapter] --> N
    R[Deterministic JSONL replay] --> N
    N --> S[Pydantic event contract]
    S --> D[Baseline drift detector]
    D --> T[Sliding event-time window]
    T --> C[Cross-source correlation engine]
    C --> I[Incident builder]
    I --> U[Incident timeline and evidence UI]
    I --> Q[Policy recommendation]
    Q --> M[Safe containment simulator]
    M --> A[Audit history]
    A --> DB[(SQLite)]
    DB --> U
```

The first deployable build emphasizes deterministic replay and the user interface. Core modules remain independently testable and will be implemented incrementally against the specifications in `.kiro/specs/`.

## 4. Technology stack

| Concern | Technology | Responsibility |
| --- | --- | --- |
| Application interface | Streamlit | Local and hosted command-center UI |
| Event contract | Pydantic v2 | Validation and serialization |
| Data utilities | Pandas | Tabular event inspection |
| Visualization | Plotly | Timeline and runtime signal views |
| Local persistence | SQLite | Incident and action history |
| Validation | Pytest, Hypothesis | Unit, integration, and property tests |
| Static checks | Ruff | Python linting |
| Engineering workflow | Kiro IDE | Spec-driven implementation and workspace hooks |
| Automation | GitHub Actions | Lint, test, and workspace checks |

Python 3.11 or newer is supported. Dependency versions are declared in `requirements.txt`.

## 5. Event contract

Every normalized event has a stable event identifier, a source/type, a UTC-aware ISO-8601 timestamp, and explicit correlation keys:

- `host_id`
- `service_id`
- `process_id`

All three linking keys are mandatory in this project contract, including for heartbeat and network observations. Adapters must provide a known entity mapping; they must not invent relationships when the mapping is unavailable.

Payload-specific measurements belong in a validated metrics mapping. Additional source context belongs in attributes. Unknown fields are rejected so schema drift is visible during development.

## 6. Correlation and incident semantics

StitchGuard uses bounded event-time windows and explicit entity relationships. A shared host, process, or service relationship is required in addition to temporal proximity. The initial demonstration uses a 60-second correlation window.

A **drift alert** describes a deviation from a configured baseline or rule. A **correlated incident** represents multiple supporting observations linked by the correlation policy. One isolated warning must not be promoted to a critical multi-source incident.

An incident timeline is an evidence-backed interpretation, not proof of causation. The UI must distinguish observed facts, rule outputs, and inferred relationships. Use wording such as "correlated evidence" and "probable sequence"; do not claim definitive root cause without independent proof.

## 7. Deterministic demonstration scenarios

The `scenarios/` directory contains original synthetic JSON Lines fixtures:

| File | Events | Intended outcome |
| --- | ---: | --- |
| `normal_runtime.jsonl` | 15 | Healthy process, network, and heartbeat baseline |
| `cascading_failure.jsonl` | 20 | Process burst followed by outbound network spike and heartbeat failure, linked within 60 seconds |
| `isolated_anomaly.jsonl` | 15 | One network spike amid otherwise healthy observations; warning, not critical incident |

These traces are fabricated for this project. They contain no production logs, credentials, personal data, or datasets from earlier projects. Replaying a scenario must produce the same event sequence and expected result on each run.

## 8. Safe containment policy

Containment is simulation-only. A playbook records a proposed action, a human approval state, a simulation result, and an audit timestamp. The implementation must never terminate host processes, alter firewall rules, modify routes, or execute operating-system commands.

The codebase must not introduce `os.kill`, subprocess execution, shell/system calls, or real firewall changes. An action marked as simulated must remain an application-level state transition with an audit record.

## 9. Installation

Clone the repository and create an isolated Python environment:

```bash
git clone https://github.com/SujitSaiY2007/stitchguard-runtime-drift.git
cd stitchguard-runtime-drift

python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

No API keys, secrets, external services, or network integrations are required by the replay workflow. Installing Python packages requires an internet connection unless the packages are already cached.

## 10. Run the application

```bash
streamlit run app.py
```

The replay workbench loads the three local JSONL scenarios through a deterministic adapter and Pydantic normalization boundary. It displays an event-time scatter timeline, normalized event records, source filters, a JSON export, and line-level data-quality results. Drift scoring, correlation, incident reconstruction, and policy simulation remain pending for the substantive Kiro phase.

## 11. Testing and quality checks

Run the same checks used by GitHub Actions:

```bash
ruff check .
pytest -q
```

The current pre-Kiro tests cover:

- Pydantic schema validation and UTC timestamps.
- Scenario event counts, identifiers, ordering, and linking keys.
- Deterministic JSONL replay and line-level parse/validation diagnostics.
- Missing-file handling and explicit entity-mapping validation.

The Kiro phase must add and run tests for window boundaries, cross-entity isolation, incident severity separation, and simulation-only policy semantics. Property-based tests should validate the completed pipeline as well as the fixed demonstrations.

## 12. Repository structure

```text
.
├── .github/workflows/ci.yml
├── .kiro/
│   ├── hooks/
│   ├── specs/
│   └── steering/
├── .streamlit/config.toml
├── adapters/
├── core/
├── database/
├── scenarios/
├── tests/
├── ui/
├── app.py
├── config.py
├── pyproject.toml
├── requirements.txt
└── README.md
```

The module boundaries are deliberate: adapters collect or replay; core modules validate, detect, correlate, build incidents, and evaluate policies; database code persists records; UI modules render state and collect user input. UI code must not implement correlation policy, and adapters must not write directly to the database.

## 13. Continuous integration and deployment

GitHub Actions runs on every push and pull request. It installs the declared dependencies, verifies that `.kiro/specs`, `.kiro/steering`, and `.kiro/hooks` exist, runs `ruff check .`, and executes `pytest -q`.

For Streamlit Community Cloud, connect this GitHub repository, select the `main` branch and `app.py` as the entry point. The repository includes its Streamlit theme configuration. No secrets configuration is necessary for deterministic replay. Streamlit Community Cloud deployment is configured in the hosting account; GitHub Actions validates the repository but does not provision that external deployment.

## 14. Kiro workflow and implementation provenance

This repository is prepared for Kiro Spec-Driven Development. The `.kiro/steering/` documents define the product, architecture, event contract, coding standards, testing expectations, security boundaries, and UI standards. The six specifications define requirements, design/data flow, task checklists, and validation plans. The project hooks are intended to support focused validation during Kiro work.

**Important provenance distinction:** The replay adapter, event normalizer, replay engine, replay UI increment, and its tests on the pre-Kiro branch were implemented outside Kiro while credits were pending. They are not represented as Kiro-generated. The presence of `.kiro/` files alone is not evidence of Kiro usage.

Kiroween requires a working application built using Kiro. Before submission, Kiro must be used substantively to implement and verify the remaining detector, event-time correlation, incident reconstruction, evidence UI, and safe policy/audit flow. The Kiro phase must also review the replay increment as needed. Record only workflows, hooks, tests, and spec tasks that were actually executed; do not claim future Kiro work as completed.

## 15. License, scope, and limitations

StitchGuard is distributed under the Apache License, Version 2.0. See the existing `LICENSE` file in the repository; it is retained as the authoritative license text.

The initial release is a deterministic, local-first demonstration foundation. It is not a production SIEM, endpoint detection agent, autonomous response system, or proof of incident causality. Live process sampling, persistence enhancements, and advanced correlation policies must be added only after their specifications and safety tests are complete.

---

**Kiroween 2026 — Frankenstein category.** The goal is to demonstrate that independently useful runtime signals become more actionable when they are normalized, correlated, explained, and connected to a safe response workflow.
