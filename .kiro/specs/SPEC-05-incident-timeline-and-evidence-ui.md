# SPEC-05 — Incident Reconstruction, Timeline, and Evidence UI

## Objective

Turn correlated evidence into a readable incident record and a high-contrast interface that lets an engineer inspect why observations were linked.

## Requirements (EARS)

- **SG-05.1:** WHEN a correlation group is accepted, THE SYSTEM SHALL construct a typed incident with ordered evidence IDs, timestamps, severity, and explanation.
- **SG-05.2:** WHEN the incident timeline is rendered, THE SYSTEM SHALL order observations by UTC event time and identify their source types.
- **SG-05.3:** WHEN an evidence link is selected, THE SYSTEM SHALL display the shared entity keys, time delta, measured value, baseline/rule, and source event.
- **SG-05.4:** WHEN the UI describes a relationship, THE SYSTEM SHALL distinguish observed facts from rule outputs and inferred causal hypotheses.
- **SG-05.5:** WHEN there is no multi-source incident, THE SYSTEM SHALL still display isolated alerts without inventing an incident chain.
- **SG-05.6:** WHEN a user exports an incident, THE SYSTEM SHALL include the incident fields and referenced evidence identifiers in a deterministic JSON representation.

## Acceptance criteria

- [ ] Incident event order is deterministic.
- [ ] Timeline visually distinguishes process, network, and heartbeat sources.
- [ ] Every displayed link has an explanation.
- [ ] UI avoids definitive root-cause language for correlated evidence.
- [ ] Isolated warning remains visible without a critical incident card.
- [ ] Empty/loading/error states are understandable.
- [ ] JSON export preserves incident and evidence IDs.

## Architecture and data flow

`incident_builder.py` constructs the domain incident. `ui/incident_timeline.py` and `ui/evidence_panel.py` render domain data only. The dashboard composes them with summary metrics. Presentation modules must not re-evaluate correlation rules or modify incident severity.

## Tasks

- [ ] Define incident construction input/output contract.
- [ ] Create deterministic event ordering and evidence-link descriptions.
- [ ] Implement timeline renderer.
- [ ] Implement evidence detail panel.
- [ ] Implement incident summary and empty states.
- [ ] Implement incident JSON export.
- [ ] Verify responsive, high-contrast labels and non-colour severity cues.

## Test plan

- Incident evidence IDs match the supplied correlation group.
- Timeline order is stable for equal timestamps using a documented tie-break.
- Each link exposes the policy explanation and entity keys.
- UI displays "correlated evidence" rather than "confirmed root cause."
- Exported JSON validates against the incident model.
