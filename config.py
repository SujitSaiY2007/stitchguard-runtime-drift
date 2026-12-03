"""Application configuration and repository-relative paths."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

APP_TITLE = "StitchGuard"
APP_SUBTITLE = "Cross-Layer Runtime Incident Reconstruction & Safe Policy Response"
CORRELATION_WINDOW_SECONDS = 60
PROJECT_ROOT = Path(__file__).resolve().parent
SCENARIOS_DIR = PROJECT_ROOT / "scenarios"

# Local audit database. The file is ignored by .gitignore (*.sqlite3), and the
# storage layer creates DATA_DIR on first initialize().
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_PATH = DATA_DIR / "stitchguard_audit.sqlite3"
DB_PATH_ENV_VAR = "STITCHGUARD_DB_PATH"
IN_MEMORY_DB = ":memory:"


def resolve_db_path(environ: Mapping[str, str] | None = None) -> Path | str:
    """Return the audit database location.

    Reads only ``STITCHGUARD_DB_PATH``. The value ``":memory:"`` is returned as
    that string, so the caller gets a private in-memory database. Any other
    non-blank value is returned as a ``Path``. An unset or blank variable gives
    ``DEFAULT_DB_PATH``. ``environ`` defaults to ``os.environ`` read at call
    time, so tests can set the variable after this module is imported.
    """
    source = os.environ if environ is None else environ
    value = source.get(DB_PATH_ENV_VAR)
    if value is None or not value.strip():
        return DEFAULT_DB_PATH
    value = value.strip()
    if value == IN_MEMORY_DB:
        return IN_MEMORY_DB
    return Path(value)

SCENARIO_FILES: dict[str, Path] = {
    "Normal Runtime": SCENARIOS_DIR / "normal_runtime.jsonl",
    "Cascading Failure": SCENARIOS_DIR / "cascading_failure.jsonl",
    "Isolated Anomaly": SCENARIOS_DIR / "isolated_anomaly.jsonl",
}

# Scenario selected when a session starts. Must be a key of SCENARIO_FILES; the
# first run reveals all of its events, so Reset then Auto-play replays the escalation.
DEFAULT_SCENARIO = "Cascading Failure"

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


@dataclass(frozen=True)
class BaselineRule:
    """Threshold rule for one event type and numeric metric.

    ``baseline_value``, ``warning_threshold`` and ``critical_threshold`` are
    expressed in ``unit``. Thresholds must satisfy
    ``baseline_value <= warning_threshold <= critical_threshold``.
    """

    rule_id: str
    event_type: str
    metric_name: str
    unit: str
    baseline_value: float
    warning_threshold: float
    critical_threshold: float
    rationale: str

    def __post_init__(self) -> None:
        if self.warning_threshold < self.baseline_value:
            raise ValueError(
                f"Rule {self.rule_id}: warning threshold {self.warning_threshold} "
                f"is below baseline value {self.baseline_value}"
            )
        if self.critical_threshold < self.warning_threshold:
            raise ValueError(
                f"Rule {self.rule_id}: critical threshold {self.critical_threshold} "
                f"is below warning threshold {self.warning_threshold}"
            )


DEFAULT_BASELINE_RULES: tuple[BaselineRule, ...] = (
    BaselineRule(
        "BL-PROC-CPU", "process", "cpu_pct", "percent", 15, 60, 85,
        "A healthy service idles at low CPU, and sustained use above 60% leaves little headroom.",
    ),
    BaselineRule(
        "BL-PROC-SPAWN", "process", "spawn_count", "processes per sample", 1, 5, 10,
        "A healthy service starts about one child process per sample, "
        "and bursts of five or more indicate unusual fan-out.",
    ),
    BaselineRule(
        "BL-NET-CONN", "network", "connection_count", "connections", 4, 20, 40,
        "A healthy service holds a handful of connections, and dozens indicate scanning or leakage.",
    ),
    BaselineRule(
        "BL-NET-BYTES", "network", "bytes_out", "bytes per sample", 6000, 250000, 800000,
        "Healthy egress is a few kilobytes per sample, and hundreds of kilobytes indicate bulk transfer.",
    ),
    BaselineRule(
        "BL-HB-LATENCY", "heartbeat", "latency_ms", "milliseconds", 50, 200, 1000,
        "A healthy heartbeat answers within tens of milliseconds, "
        "and a second of delay indicates a stalled service.",
    ),
    BaselineRule(
        "BL-HB-MISSES", "heartbeat", "consecutive_misses", "count", 0, 1, 3,
        "A healthy service never misses a heartbeat, so any miss is drift "
        "and three misses indicate an unresponsive service.",
    ),
)
