"""Application configuration and repository-relative paths."""

from pathlib import Path

APP_TITLE = "StitchGuard"
APP_SUBTITLE = "Cross-Layer Runtime Incident Reconstruction & Safe Policy Response"
CORRELATION_WINDOW_SECONDS = 60
PROJECT_ROOT = Path(__file__).resolve().parent
SCENARIOS_DIR = PROJECT_ROOT / "scenarios"

SCENARIO_FILES: dict[str, Path] = {
    "Normal Runtime": SCENARIOS_DIR / "normal_runtime.jsonl",
    "Cascading Failure": SCENARIOS_DIR / "cascading_failure.jsonl",
    "Isolated Anomaly": SCENARIOS_DIR / "isolated_anomaly.jsonl",
}

SCENARIO_DESCRIPTIONS: dict[str, str] = {
    "Normal Runtime": "Healthy process, network, and heartbeat observations.",
    "Cascading Failure": (
        "A process burst precedes an outbound network spike and heartbeat degradation "
        "inside the configured 60-second event-time window."
    ),
    "Isolated Anomaly": (
        "One network spike appears while process and heartbeat observations remain healthy. "
        "The intended interpretation is a warning, not a critical multi-source incident."
    ),
}

REQUIRED_KIRO_FILES: tuple[str, ...] = (
    ".kiro/steering/product.md",
    ".kiro/steering/architecture.md",
    ".kiro/steering/event-contract.md",
    ".kiro/steering/coding-standards.md",
    ".kiro/steering/testing.md",
    ".kiro/steering/security.md",
    ".kiro/steering/ui-design.md",
    ".kiro/specs/SPEC-01-foundation.md",
    ".kiro/specs/SPEC-02-event-contract.md",
    ".kiro/specs/SPEC-03-telemetry-and-replay.md",
    ".kiro/specs/SPEC-04-drift-and-correlation-engine.md",
    ".kiro/specs/SPEC-05-incident-timeline-and-evidence-ui.md",
    ".kiro/specs/SPEC-06-policy-simulator.md",
    ".kiro/hooks/event-contract-validator.json",
    ".kiro/hooks/targeted-test-runner.json",
    ".kiro/hooks/pre-commit-quality-gate.json",
)
