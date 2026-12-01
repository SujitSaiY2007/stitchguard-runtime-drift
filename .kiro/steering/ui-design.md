# UI Design Steering — Neobrutalist SOC Command Center

## Design intent

The interface should resemble a high-contrast operations console: dense but legible, direct, and evidence-oriented. Neobrutalist styling should clarify hierarchy rather than decorate every control.

## Theme tokens

The canonical Streamlit theme is configured in `.streamlit/config.toml`:
- Background: `#0B0B0F`
- Secondary surface: `#14141C`
- Primary text: `#FFFFFF`
- Primary accent: `#00FF66`

Severity tokens:
- Informational: cool neutral.
- Warning: amber `#FFB020`.
- High: orange `#FF6B35`.
- Critical: red `#FF3B4F`.
- Healthy: green `#00FF66`.

## Component styling

- Use strong 2px borders for primary panels and cards.
- Use hard offset shadows; avoid soft glassmorphism.
- Use monospace type for event IDs, process IDs, timestamps, rule IDs, and metric values.
- Use bold sans-serif labels for section titles.
- Maintain clear spacing and alignment.
- Use green only for healthy state/primary action, amber for warnings, and red for critical state.
- Provide visible focus and selection states.
- Keep charts labelled and explain units; do not rely on colour alone.

## Command-center information hierarchy

1. Header: product name, replay mode, selected scenario, source status.
2. KPI strip: events received, sources represented, active alerts, incidents.
3. Event stream: source, UTC timestamp, entity IDs, key measurement.
4. Incident timeline: ordered events and visible links with explanation.
5. Evidence panel: observed values, baseline/rule, shared entity keys, time delta.
6. Playbook panel: recommendation, simulation status, audit record.

## Interaction rules

- Replay controls must be explicit and deterministic.
- Distinguish "Replay" from "Live" collection state.
- Show when a source is unavailable or a field could not be mapped.
- Do not use "Root Cause Confirmed" for correlated events.
- Label every simulated action with "SIMULATION ONLY".
- Maintain readable contrast and keyboard-friendly controls.

## Streamlit implementation

Use the theme config first, then small scoped CSS additions in UI modules. Avoid global CSS selectors that make Streamlit controls unusable. The first bootable shell should display scenario data without requiring core engine implementations.
