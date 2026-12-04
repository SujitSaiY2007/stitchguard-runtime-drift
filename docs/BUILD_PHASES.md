# StitchGuard build phases and implementation provenance

**Updated:** 2026-12-03  
**Hackathon:** Kiroween 2026 — Frankenstein  
**Status:** Complete. Phase 1 below was prepared outside Kiro; phase 2 is the Kiro-built product.

## Phase 1 (1 to 2 Dec 2026): foundation prepared outside Kiro

### Why the work is staged

The public Kiroween rules require a working software application built using Kiro and warn that insufficient Kiro use can lead to disqualification. This interim increment is intended to keep engineering progress moving while the requested Kiro credits are pending. It is not presented as the final Kiro-built submission.

### Completed outside Kiro

- Deterministic JSONL file reader with row-level parsing diagnostics.
- Pydantic event normalization using the existing strict event contract.
- File-order-preserving replay results with explicit accepted/skipped counts.
- Streamlit replay timeline, source filter, normalized JSON export, and data-quality view.
- Offline tests for all committed scenarios, replay repeatability, malformed rows, and missing entity mappings.

This work is **not attributed to Kiro**. The presence of `.kiro/` specs, steering documents, and hooks is workspace preparation, not evidence that Kiro executed or authored this increment.

### What was reserved for Kiro

Kiro must be used for meaningful implementation and verification, not merely for documentation or cosmetic edits. The planned Kiro phase includes:

1. Baseline configuration and explainable drift scoring.
2. Event-time sliding window, boundary semantics, duplicate handling, and cross-source correlation.
3. Evidence-group to incident construction and incident timeline/evidence UI.
4. Simulation-only policy recommendation, explicit approval flow, and audit persistence.
5. End-to-end scenario verification: healthy baseline, cascading multi-source incident, and isolated warning.
6. Kiro spec task updates, workspace hooks, test runs, and a truthful implementation log.

The Kiro phase must review and improve the existing replay implementation as required by the specs. Do not claim a spec or hook was executed unless it was actually run in Kiro.

## Phase 2 (from 3 Dec 2026): built with Kiro

All phase 2 commits are prefixed `kiro:`. See [KIRO_USAGE.md](../KIRO_USAGE.md) for the full account.

| Native Kiro spec | Delivered | Status |
| --- | --- | --- |
| `drift-and-correlation-engine` | Baseline rules, drift detector, sliding window, correlation engine, severity ladder, 121 tests including 9 Hypothesis property tests | Complete (commit `ab3ae42`) |
| `incident-autopsy-and-safe-response` | Incident builder, isolated findings, approval-gated policy simulator, SQLite audit, pipeline, Autopsy UI, read-only MCP server | Complete (commit `466697f`); live-escalation polish in `55e53cd` |

## Safety and data boundaries

- All committed scenarios are synthetic and local.
- Replay does not call external APIs or require credentials.
- No live endpoint collection is enabled by this interim increment.
- Containment is an application-only simulation behind explicit approval; it cannot terminate processes, invoke shell commands, or change firewall or service state.
- Correlation must not be described as proof of causation.

## Submission gate

Submit only when both Kiro specs are complete, CI is green on `main`, the live app runs all three scenarios, and the video, repository and Devpost materials meet the official rules.
