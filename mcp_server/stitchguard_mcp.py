"""Read-only StitchGuard MCP server (FastMCP over stdio).

The server exposes four tools to Kiro chat: ``list_scenarios``,
``analyze_scenario``, ``get_incident`` and ``explain_link``. Every result comes
from ``core.pipeline.run_scenario`` on one of the version-controlled scenarios
in ``config.SCENARIO_FILES``. There is no approval or simulation tool and the
audit storage is never imported, so the server cannot change anything.

Launch it from the workspace root with ``python -m mcp_server.stitchguard_mcp``,
or from any directory with ``python <absolute path>/mcp_server/stitchguard_mcp.py``.
The bootstrap below finds the repository root from this file, so project imports
and scenario paths never depend on the working directory.

Correlation is a hypothesis. Incident output says "correlated, not proven", and
isolated findings carry only their Isolated_Signal_Text.
"""

from __future__ import annotations

import functools
import json
import sys
from datetime import datetime
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations


def ensure_repo_on_path(sys_path: list[str], module_file: Path) -> Path:
    """Insert the repository root (parent of ``mcp_server/``) at ``sys_path[0]`` if missing.

    Entries are compared as ``Path`` values, so on Windows a copy of the root
    that differs only in letter case or separators counts as present. Only the
    given list changes.

    Args:
        sys_path: The import path list to update, normally ``sys.path``.
        module_file: This module's file, normally ``Path(__file__)``.

    Returns:
        The repository root, the directory that holds ``config.py``.
    """
    root = module_file.resolve().parents[1]
    present = any(isinstance(entry, str) and entry and Path(entry) == root for entry in sys_path)
    if not present:
        sys_path.insert(0, str(root))
    return root


REPO_ROOT = ensure_repo_on_path(sys.path, Path(__file__))

from config import SCENARIO_DESCRIPTIONS, SCENARIO_FILES  # noqa: E402
from core.correlation_engine import CorrelationResult  # noqa: E402
from core.event_schema import Severity  # noqa: E402
from core.incident_builder import CORRELATED_NOT_PROVEN, contains_forbidden_wording  # noqa: E402
from core.incident_builder import IncidentRecord, IsolatedFinding  # noqa: E402
from core.pipeline import PipelineResult, export_incident, run_scenario  # noqa: E402

__all__ = [
    "REPO_ROOT",
    "SERVER_NAME",
    "analyze_scenario",
    "ensure_repo_on_path",
    "explain_link",
    "get_incident",
    "list_scenarios",
    "mcp",
]

SERVER_NAME = "stitchguard"

# Every tool only reads version-controlled fixtures and returns analysis.
_READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
_INCIDENT_SEVERITIES = frozenset({Severity.HIGH, Severity.CRITICAL})
# A scenario argument is a name or file stem, never a path.
_PATH_MARKERS = ("/", "\\", "..", ":")
_INCIDENT_SUMMARY_FIELDS = frozenset(
    {
        "incident_id",
        "title",
        "severity",
        "status",
        "start_time",
        "end_time",
        "host_id",
        "service_id",
        "process_id",
        "correlation_window_seconds",
        "explanation",
        "causal_status",
    }
)
_FINDING_SUMMARY_FIELDS = frozenset(
    {
        "finding_id",
        "label",
        "severity",
        "event_ids",
        "alert_ids",
        "sources",
        "event_types",
        "rule_ids",
        "window_start",
        "window_end",
        "explanation",
    }
)

mcp = FastMCP(
    SERVER_NAME,
    instructions=(
        "Read-only StitchGuard analysis of replayed runtime telemetry scenarios. "
        "Incidents are correlated, not proven: shared keys and timing show a candidate "
        "relationship, not proof of origin. Isolated signals are not escalated. "
        "This server cannot approve or simulate containment actions."
    ),
)


# --- Scenario resolution and cached analysis -------------------------------------------


def _valid_names() -> str:
    return ", ".join(f"{name!r} ({path.stem})" for name, path in SCENARIO_FILES.items())


def _resolve(scenario: str) -> tuple[str, Path]:
    """Return ``(name, path)`` for a configured scenario name or file stem.

    Matching is case-insensitive and ignores surrounding whitespace. The input
    never becomes a path: anything that is not a configured name or stem raises.

    Raises:
        ValueError: The argument is not a string, looks like a path, or matches
            no configured scenario. The message lists the valid names.
    """
    if not isinstance(scenario, str):
        raise ValueError(f"scenario must be a string; valid: {_valid_names()}")
    wanted = scenario.strip().casefold()
    if any(marker in wanted for marker in _PATH_MARKERS):
        raise ValueError(
            f"scenario {scenario!r} looks like a path; pass a scenario name or file stem. "
            f"valid: {_valid_names()}"
        )
    for name, path in SCENARIO_FILES.items():
        if wanted in (name.casefold(), path.stem.casefold()):
            return name, path
    raise ValueError(f"unknown scenario {scenario!r}; valid: {_valid_names()}")


@functools.lru_cache(maxsize=8)
def _result(path: Path) -> PipelineResult:
    """Run the pipeline once per scenario file per process (fixtures are version-controlled)."""
    return run_scenario(path)


def _analysis(scenario: str) -> tuple[str, Path, PipelineResult]:
    name, path = _resolve(scenario)
    return name, path, _result(path)


# --- Summaries --------------------------------------------------------------------------


def _incident_summary(result: PipelineResult, record: IncidentRecord) -> dict[str, object]:
    incident = record.incident
    summary: dict[str, object] = incident.model_dump(mode="json", include=_INCIDENT_SUMMARY_FIELDS)
    summary.update(
        {
            "note": CORRELATED_NOT_PROVEN,
            "group_id": record.correlation.group_id,
            "event_types": [event_type.value for event_type in record.event_types],
            "evidence_count": len(incident.evidence_event_ids),
            "alert_count": len(incident.alert_ids),
            "recommended_actions": [
                action.action_type.value
                for action in result.recommendations_for(incident.incident_id)
            ],
            "simulation_only": True,
        }
    )
    return summary


def _finding_summary(finding: IsolatedFinding) -> dict[str, object]:
    return finding.model_dump(mode="json", include=_FINDING_SUMMARY_FIELDS)


def _owning_group(result: PipelineResult, event_id: str) -> CorrelationResult | None:
    """Return the Correlation_Result that holds ``event_id``; each event is in at most one."""
    for group in result.report.results:
        if event_id in group.event_ids:
            return group
    return None


def _shared_keys_text(group: CorrelationResult) -> str:
    if not group.shared_keys:
        return "no entity key"
    return " and ".join(f"{item.key}={item.value}" for item in group.shared_keys)


# --- Tools ------------------------------------------------------------------------------


@mcp.tool(annotations=_READ_ONLY)
def list_scenarios() -> list[dict[str, str]]:
    """List the replay scenarios StitchGuard can analyse.

    Returns one entry per scenario with its display ``name``, file ``stem`` and
    ``description``. Either the name or the stem can be passed as ``scenario``
    to the other tools.
    """
    return [
        {"name": name, "stem": path.stem, "description": SCENARIO_DESCRIPTIONS.get(name, "")}
        for name, path in SCENARIO_FILES.items()
    ]


@mcp.tool(annotations=_READ_ONLY)
def analyze_scenario(scenario: str) -> dict[str, object]:
    """Analyse one replay scenario and summarise its incidents and isolated signals.

    Args:
        scenario: A scenario name or file stem from ``list_scenarios``.

    Returns the counts of events, alerts, replay issues, incidents, isolated
    findings and recommended (simulation-only) actions, plus one summary per
    incident and per isolated finding. Incidents are correlated, not proven.
    """
    name, path, result = _analysis(scenario)
    return {
        "scenario": name,
        "stem": path.stem,
        "counts": {
            "events": len(result.events),
            "alerts": len(result.alerts),
            "issues": len(result.issues),
            "incidents": len(result.incidents),
            "findings": len(result.findings),
            "recommendations": len(result.recommendations),
        },
        "incidents": [_incident_summary(result, record) for record in result.incidents],
        "findings": [_finding_summary(finding) for finding in result.findings],
    }


@mcp.tool(annotations=_READ_ONLY)
def get_incident(scenario: str, incident_id: str) -> dict[str, object]:
    """Return the full evidence export for one incident.

    Args:
        scenario: A scenario name or file stem from ``list_scenarios``.
        incident_id: An ``incident_id`` from ``analyze_scenario``.

    Returns the incident, its correlation result, evidence events, alerts and
    simulation-only recommendations, with the note "correlated, not proven".
    The audit history is empty because this server never reads or writes the
    audit store.
    """
    name, _, result = _analysis(scenario)
    known = [record.incident.incident_id for record in result.incidents]
    if incident_id not in known:
        raise ValueError(
            f"unknown incident {incident_id!r} in scenario {name!r}; "
            f"valid: {', '.join(known) or 'none'}"
        )
    return json.loads(export_incident(result, incident_id))


@mcp.tool(annotations=_READ_ONLY)
def explain_link(scenario: str, earlier_event_id: str, later_event_id: str) -> dict[str, object]:
    """Explain whether two events of a scenario are linked, and by what evidence.

    Args:
        scenario: A scenario name or file stem from ``list_scenarios``.
        earlier_event_id: The first event ID (order does not matter).
        later_event_id: The second event ID. Pass the same ID twice to describe
            the group of a single-event isolated signal.

    When both events are in the same incident group, returns ``linked`` true,
    the ``group_id``, ``incident_id``, shared keys, the absolute time difference
    in seconds and an explanation that says "correlated, not proven". When both
    are in the same isolated-signal group, returns the ``finding_id`` and the
    finding's own explanation instead. Otherwise returns ``linked`` false and a
    reason.
    """
    name, _, result = _analysis(scenario)
    timestamps: dict[str, datetime] = {}
    for event in result.events:
        timestamps.setdefault(event.event_id, event.timestamp)
    for event_id in (earlier_event_id, later_event_id):
        if not isinstance(event_id, str) or event_id not in timestamps:
            raise ValueError(f"unknown event {event_id!r} in scenario {name!r}")

    base: dict[str, object] = {
        "scenario": name,
        "earlier_event_id": earlier_event_id,
        "later_event_id": later_event_id,
    }
    earlier_group = _owning_group(result, earlier_event_id)
    later_group = _owning_group(result, later_event_id)
    if (
        earlier_group is None
        or later_group is None
        or earlier_group.group_id != later_group.group_id
    ):
        return {
            **base,
            "linked": False,
            "earlier_group_id": earlier_group.group_id if earlier_group else None,
            "later_group_id": later_group.group_id if later_group else None,
            "reason": _unlinked_reason(
                earlier_event_id, earlier_group, later_event_id, later_group
            ),
        }

    group = earlier_group
    delta_seconds = abs(
        (timestamps[later_event_id] - timestamps[earlier_event_id]).total_seconds()
    )
    linked: dict[str, object] = {
        **base,
        "linked": True,
        "group_id": group.group_id,
        "severity": group.severity.value,
        "shared_keys": {item.key: item.value for item in group.shared_keys},
        "delta_seconds": delta_seconds,
    }

    if group.severity in _INCIDENT_SEVERITIES:
        record = next(
            record for record in result.incidents if record.correlation.group_id == group.group_id
        )
        explanation = (
            f"These events are {CORRELATED_NOT_PROVEN}: both belong to group {group.group_id} "
            f"and share {_shared_keys_text(group)}. They are {delta_seconds:.1f} s apart "
            "in event time."
        )
        if contains_forbidden_wording(explanation):
            raise ValueError(
                f"group {group.group_id}: identifiers would put forbidden wording "
                "into the link explanation"
            )
        return {
            **linked,
            "incident_id": record.incident.incident_id,
            "explanation": explanation,
        }

    finding = next(finding for finding in result.findings if finding.event_ids == group.event_ids)
    return {
        **linked,
        "finding_id": finding.finding_id,
        "label": finding.label,
        "explanation": finding.explanation,
    }


def _unlinked_reason(
    earlier_event_id: str,
    earlier_group: CorrelationResult | None,
    later_event_id: str,
    later_group: CorrelationResult | None,
) -> str:
    if earlier_group is None and later_group is None:
        return f"neither {earlier_event_id} nor {later_event_id} is in a correlation group"
    if earlier_group is None:
        return f"{earlier_event_id} is in no correlation group"
    if later_group is None:
        return f"{later_event_id} is in no correlation group"
    return (
        f"{earlier_event_id} and {later_event_id} are in different correlation groups "
        f"({earlier_group.group_id} and {later_group.group_id})"
    )


if __name__ == "__main__":
    mcp.run()
