# How we used Kiro

**Links:** [Live app](https://stitchguard-runtime-drift-c9avvjtsvcwbunvwglocnr.streamlit.app/) · [Demo video](https://youtu.be/vYvBz5n14RE) · [Source code](https://github.com/SujitSaiY2007/stitchguard-runtime-drift)

StitchGuard's drift detector, sliding window, correlation engine, incident builder, approval-gated policy simulator, SQLite audit storage, pipeline, Autopsy UI and MCP server were all built in the **Kiro IDE** through native specs. This page is the write-up for the Kiroween 2026 judges. Across the whole build we used about 624 of our 4,000 Kiro credits.

## 1. Spec-driven development

We built the product with two native Kiro specs. Each one had a human review gate between requirements, design and tasks, and no code was written until the design was approved.

### `drift-and-correlation-engine`

[`.kiro/specs/drift-and-correlation-engine/`](.kiro/specs/drift-and-correlation-engine/)

- **Scope:** per-metric baseline rules, a 60-second event-time `SlidingWindow`, entity-linked `correlate_events`, a severity ladder, and frozen `CorrelationResult` and `CorrelationReport` models.
- **What the review gates changed:**
  - The first draft anchored the window on the latest event seen, which would make batch results depend on arrival order. We changed the batch API to sort by `(timestamp, event_id)` first and kept late-event handling for streaming only.
  - Conflicting duplicate IDs originally raised an error. We changed them to keep the first payload and record a conflict, so bad input can never crash the UI.
  - Invalid metric values are caught per event and reported in `invalid_events`.
  - Thresholds live in `config.py` with a one-line rationale each and may never reference scenario files.
  - We added a severity ladder: 1 source gives warning, 2 give high, 3 (or 2 with a critical alert) give critical.
- **Scoping for the deadline:** Kiro proposed 33 property tests. We kept the 9 that protect the most important invariants, and the rest remain documented in `design.md`.
- **Result:** all tasks complete, with Ruff clean and 121 tests passing. It took about 29 minutes and roughly 40 credits.

### `incident-autopsy-and-safe-response`

[`.kiro/specs/incident-autopsy-and-safe-response/`](.kiro/specs/incident-autopsy-and-safe-response/)

- **Scope:** incident builder, isolated-signal findings, the policy simulator, SQLite audit, `core/pipeline.py`, the Autopsy UI and the read-only MCP server.
- **What the review gates changed:**
  - A single-source group must read as an isolated signal with no corroborating sources, never "these events are correlated".
  - An incident's service is the one with the most evidence, not simply the first event's.
  - Auto-play lives in the UI layer only, so the core stays timer-free and deterministic. Stitches draw progressively as their events are revealed.
- **Kiro's own design choices that we accepted:**
  - an import allow-list (rather than a deny-list) to prove the simulator's safety
  - a Reject button, so refusals are audited too
  - replay-time action timestamps, which keep output deterministic
  - a read-only MCP server
- **Result:** all 37 tasks complete. The suite grew to 481 tests, with Ruff clean.
- **Polish pass:** after reviewing the running app, we updated this spec and Kiro implemented the changes. Incidents now escalate live from High to Critical as evidence is revealed, the timeline keeps a fixed axis with thicker stitches, the evidence panel was reorganised, and the audit history shows each action's status. The suite now has 566 tests.

The six `SPEC-0x.md` files in `.kiro/specs/` are the earlier reference specs that the native specs were generated from.

### Spec versus vibe coding

We used specs for everything with correctness or safety rules, because every requirement maps to a test. Even the UI polish pass went through the spec: we changed the requirements first, then let Kiro implement them.

## 2. Steering

Seven documents in [`.kiro/steering/`](.kiro/steering/) kept Kiro consistent across both specs and chats:

| File | What it enforces |
| --- | --- |
| `product.md` | Purpose, users and feature boundaries |
| `architecture.md` | Module boundaries; the UI holds no detection logic; timers only in the UI layer |
| `event-contract.md` | The normalized event schema and its linking keys |
| `coding-standards.md` | Python style, typing and naming |
| `testing.md` | Unit, scenario and Hypothesis property-test expectations |
| `security.md` | Simulation only, with no shell, process or firewall actions |
| `ui-design.md` | The near-black neobrutalist look and the "stitch" visual language |

## 3. Agent hooks

Three hooks in [`.kiro/hooks/`](.kiro/hooks/) use Kiro's v1 hook format:

| Hook | Trigger | Action |
| --- | --- | --- |
| Event contract validator | `PostFileSave` on `core/event_schema.py`, `adapters/*.py`, `scenarios/*.jsonl` | Re-validates the schema and every scenario fixture |
| Targeted test runner | `PostFileSave` on Python sources and tests | Runs the test suite so regressions show up during the session |
| Pre-task quality gate | `PreTaskExec` | Runs `ruff check .` and `pytest -q` before every spec task, so no task starts on a broken build |


## 4. Property-based testing

17 Hypothesis property tests check invariants rather than hand-picked examples:

- results are identical for any arrival order of the same events
- events on different hosts are never linked
- no group spans more than 60 seconds
- identical duplicates have no effect, and conflicting duplicates are recorded, never raised
- invalid events are isolated and never crash the pipeline
- the severity ladder holds for every source combination
- explanations never use causal wording
- reports survive a JSON round trip
- no simulation happens without approval
- the policy module imports only allow-listed modules

**A real bug found by a property test.** The threshold-banding property generated a denormal critical threshold, which made `_deviation_score` overflow to infinity. Kiro fixed it by clamping the ratio. No hand-written example would have caught it.


## 5. MCP

We built a read-only MCP server, [`mcp_server/stitchguard_mcp.py`](mcp_server/stitchguard_mcp.py), with the official Python SDK (FastMCP). It is registered in `.kiro/settings/mcp.json` and has four tools:

- `list_scenarios`
- `analyze_scenario`
- `get_incident`
- `explain_link`

Inside Kiro you can ask *"why was the heartbeat failure linked to the network spike?"*, and Kiro answers from StitchGuard's own evidence: the shared keys, the time gap and the triggered rules. There is deliberately no approve or simulate tool.


## 6. What we decided versus what Kiro did

- **We decided:** the scope, the safety rules, the severity ladder, the rationale for each threshold, every change at the review gates, and which tests to keep.
- **Kiro did:** drafted the requirements, designs and task plans; implemented the code and tests; ran the hooks; and found and fixed the overflow bug.

## 7. Provenance

Commits prefixed `kiro:` contain work produced in Kiro. Earlier commits are a foundation prepared before Kiro credits were available. They are listed in [docs/BUILD_PHASES.md](docs/BUILD_PHASES.md) and in the README's pre-existing work section.
