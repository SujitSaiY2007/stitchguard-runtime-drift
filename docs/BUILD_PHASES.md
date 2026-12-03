# StitchGuard build phases and implementation provenance

**Snapshot date:** 2026-12-02  
**Hackathon:** Kiroween 2026 — Frankenstein  
**Status:** Pre-Kiro replay foundation in progress; not yet a final hackathon submission.

## Why the work is staged

The public Kiroween rules require a working software application built using Kiro and warn that insufficient Kiro use can lead to disqualification. This interim increment is intended to keep engineering progress moving while the requested Kiro credits are pending. It is not presented as the final Kiro-built submission.

## Completed outside Kiro in this interim increment

- Deterministic JSONL file reader with row-level parsing diagnostics.
- Pydantic event normalization using the existing strict event contract.
- File-order-preserving replay results with explicit accepted/skipped counts.
- Streamlit replay timeline, source filter, normalized JSON export, and data-quality view.
- Offline tests for all committed scenarios, replay repeatability, malformed rows, and missing entity mappings.

This work is **not attributed to Kiro**. The presence of `.kiro/` specs, steering documents, and hooks is workspace preparation, not evidence that Kiro executed or authored this increment.

## Reserved for substantive Kiro work before submission

Kiro must be used for meaningful implementation and verification, not merely for documentation or cosmetic edits. The planned Kiro phase includes:

1. Baseline configuration and explainable drift scoring.
2. Event-time sliding window, boundary semantics, duplicate handling, and cross-source correlation.
3. Evidence-group to incident construction and incident timeline/evidence UI.
4. Simulation-only policy recommendation, explicit approval flow, and audit persistence.
5. End-to-end scenario verification: healthy baseline, cascading multi-source incident, and isolated warning.
6. Kiro spec task updates, workspace hooks, test runs, and a truthful implementation log.

The Kiro phase must review and improve the existing replay implementation as required by the specs. Do not claim a spec or hook was executed unless it was actually run in Kiro.

## Safety and data boundaries

- All committed scenarios are synthetic and local.
- Replay does not call external APIs or require credentials.
- No live endpoint collection is enabled by this interim increment.
- Containment remains a future application-only simulation; this build cannot terminate processes, invoke shell commands, or change firewall/service state.
- Correlation must not be described as proof of causation.

## Submission gate

Do not describe StitchGuard as complete or submit it as a compliant Kiroween project until substantive Kiro use has occurred, the remaining pipeline is implemented, all required tests pass, and the public demo/repository/submission materials satisfy the official rules.
