"""Scenario pipeline: one call from a JSONL file to everything the UI shows.

``run_scenario`` replays a scenario and hands the events to ``analyse_events``,
which derives drift alerts, correlates events, builds incidents and isolated
findings, recommends simulation-only actions for incidents and builds the
initial Simulated_Environment.

``PipelineResult.frame(N)`` runs ``analyse_events`` again on the first N events
in file order (the Prefix_Result), as if the file ended after event N. Alerts,
records, recommendations, the initial environment and sutures of a frame all
come from that prefix run, so an incident escalates while the operator steps.
Only the Scenario_Time_Span is read from events after the cursor. The UI never
runs detection or correlation itself.

The module reads no clock, starts no timers, keeps no cache or other
module-level mutable state, and touches the file system only through
``replay_jsonl``. It does not import Streamlit, Plotly or the storage layer;
audit entries reach ``export_incident`` as plain JSON-safe mappings.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from config import CORRELATION_WINDOW_SECONDS
from core.baseline_detector import detect_drift
from core.correlation_engine import CorrelationReport, correlate_events
from core.event_schema import (
    ContainmentAction,
    DriftAlert,
    EventType,
    NormalizedEvent,
    Severity,
)
from core.incident_builder import (
    CORRELATED_NOT_PROVEN,
    LANE_ORDER,
    CrossLaneLink,
    IncidentRecord,
    IsolatedFinding,
    build_incidents,
)
from core.policy_engine import SimulatedEnvironment, initial_environment, recommend_actions
from core.replay_engine import ReplayIssue, replay_jsonl

__all__ = [
    "AlertLevel",
    "PipelineResult",
    "ReplayFrame",
    "analyse_events",
    "export_incident",
    "run_scenario",
]

AlertLevel = Literal["none", "warning", "critical"]

_CRITICAL_ALERT_SEVERITIES = frozenset({Severity.HIGH, Severity.CRITICAL})


def _first_seen(events: Sequence[NormalizedEvent]) -> dict[str, NormalizedEvent]:
    """Map each event ID to its first occurrence, matching the engine's de-duplication."""
    lookup: dict[str, NormalizedEvent] = {}
    for event in events:
        lookup.setdefault(event.event_id, event)
    return lookup


@dataclass(frozen=True)
class ReplayFrame:
    """The analysis as seen after the first ``cursor`` events in file order.

    ``analysis`` is the Prefix_Result: ``analyse_events`` run on the revealed
    events only, as if the file ended after event ``cursor``. ``alerts``,
    ``incidents``, ``findings``, ``recommendations`` and ``initial_environment``
    are read from it, so a record shows the severity its revealed evidence
    supports. ``sutures`` holds every cross-lane link of the Prefix_Result's
    incidents and findings, ordered by the later event's ``(timestamp,
    event_id)``. ``time_span`` is the only value taken from unrevealed events.
    """

    cursor: int
    total: int
    events: tuple[NormalizedEvent, ...]
    alerts: tuple[DriftAlert, ...]
    incidents: tuple[IncidentRecord, ...]
    findings: tuple[IsolatedFinding, ...]
    sutures: tuple[CrossLaneLink, ...]
    replay_time: datetime | None
    """Latest revealed event timestamp (event time, UTC); ``None`` at cursor 0."""
    analysis: PipelineResult
    """The Prefix_Result of ``events``."""
    time_span: tuple[datetime, datetime] | None
    """Scenario_Time_Span: earliest and latest timestamps of the whole scenario."""

    @property
    def recommendations(self) -> tuple[ContainmentAction, ...]:
        """Proposed actions of the Prefix_Result, in incident order."""
        return self.analysis.recommendations

    @property
    def initial_environment(self) -> SimulatedEnvironment:
        """Initial Simulated_Environment of the Prefix_Result."""
        return self.analysis.initial_environment

    def incident(self, incident_id: str) -> IncidentRecord:
        """Return the Prefix_Result's Incident_Record with ``incident_id``.

        Raises:
            LookupError: No incident in this frame has that ID.
        """
        return self.analysis.incident(incident_id)

    def recommendations_for(self, incident_id: str) -> tuple[ContainmentAction, ...]:
        """Return the Prefix_Result's proposed actions for one incident.

        Raises:
            LookupError: No incident in this frame has that ID.
        """
        return self.analysis.recommendations_for(incident_id)

    def alert_level(self, event_id: str) -> AlertLevel:
        """Return the strongest revealed alert level for one event.

        ``"critical"`` when any revealed alert on the event is HIGH or CRITICAL,
        ``"warning"`` when the strongest is WARNING, and ``"none"`` otherwise.
        """
        level: AlertLevel = "none"
        for alert in self.alerts:
            if event_id not in alert.event_ids:
                continue
            if alert.severity in _CRITICAL_ALERT_SEVERITIES:
                return "critical"
            if alert.severity == Severity.WARNING:
                level = "warning"
        return level

    @property
    def sources(self) -> tuple[EventType, ...]:
        """Distinct revealed event types, in lane order (process, network, heartbeat)."""
        present = {event.event_type for event in self.events}
        return tuple(lane for lane in LANE_ORDER if lane in present)


@dataclass(frozen=True)
class PipelineResult:
    """Every analysis output for one scenario replay.

    ``events`` and ``issues`` are the replay output in file order. ``alerts`` are
    the detector alerts for valid first-seen events, sorted by
    ``(created_at, alert_id)``. ``recommendations`` are proposed simulation-only
    actions for incidents only, concatenated in incident order.
    ``window_seconds`` is the correlation window of this run; ``frame`` reuses it
    for every prefix run.
    """

    source_name: str
    events: tuple[NormalizedEvent, ...]
    issues: tuple[ReplayIssue, ...]
    records_seen: int
    alerts: tuple[DriftAlert, ...]
    report: CorrelationReport
    incidents: tuple[IncidentRecord, ...]
    findings: tuple[IsolatedFinding, ...]
    recommendations: tuple[ContainmentAction, ...]
    initial_environment: SimulatedEnvironment
    window_seconds: int = CORRELATION_WINDOW_SECONDS

    def frame(self, cursor: int) -> ReplayFrame:
        """Return the Replay_Frame after revealing the first ``cursor`` events.

        ``cursor`` is clamped to ``0..len(events)``. Events are revealed in file
        order, and the frame's analysis is a fresh ``analyse_events`` run on
        those events alone (the Prefix_Result, with no file issues and
        ``records_seen`` equal to the cursor). Only ``time_span`` comes from the
        whole scenario. The call is pure and uncached; equal inputs give equal
        frames.
        """
        total = len(self.events)
        clamped = max(0, min(cursor, total))
        revealed_events = self.events[:clamped]
        analysis = analyse_events(
            revealed_events,
            source_name=self.source_name,
            issues=(),
            records_seen=clamped,
            window_seconds=self.window_seconds,
        )

        lookup = _first_seen(revealed_events)
        links = [
            link
            for owner in (*analysis.incidents, *analysis.findings)
            for link in owner.cross_lane_links
        ]
        sutures = tuple(
            sorted(
                links,
                key=lambda link: (
                    lookup[link.later_event_id].timestamp,
                    link.later_event_id,
                    link.group_id,
                    link.earlier_event_id,
                ),
            )
        )

        replay_time = (
            max(event.timestamp for event in revealed_events) if revealed_events else None
        )
        time_span = (
            (
                min(event.timestamp for event in self.events),
                max(event.timestamp for event in self.events),
            )
            if self.events
            else None
        )
        return ReplayFrame(
            cursor=clamped,
            total=total,
            events=revealed_events,
            alerts=analysis.alerts,
            incidents=analysis.incidents,
            findings=analysis.findings,
            sutures=sutures,
            replay_time=replay_time,
            analysis=analysis,
            time_span=time_span,
        )

    def incident(self, incident_id: str) -> IncidentRecord:
        """Return the Incident_Record with ``incident_id``.

        Raises:
            LookupError: No incident in this result has that ID.
        """
        for record in self.incidents:
            if record.incident.incident_id == incident_id:
                return record
        raise LookupError(f"incident {incident_id} not found in {self.source_name}")

    def recommendations_for(self, incident_id: str) -> tuple[ContainmentAction, ...]:
        """Return the proposed actions for one incident, in recommendation order.

        Raises:
            LookupError: No incident in this result has that ID.
        """
        self.incident(incident_id)
        return tuple(
            action for action in self.recommendations if action.incident_id == incident_id
        )


def run_scenario(
    path: Path | str, *, window_seconds: int = CORRELATION_WINDOW_SECONDS
) -> PipelineResult:
    """Replay one scenario file and return every analysis result.

    Steps: ``replay_jsonl``, then ``analyse_events`` on the replayed events with
    the replay's source name, issues and ``records_seen``.

    A missing or unreadable file does not raise: the result holds the file-level
    issue and empty outputs. Malformed lines stay in ``issues`` and events with
    invalid metric values stay in ``report.invalid_events``; the remaining valid
    events are analysed.

    Args:
        path: Scenario JSONL file.
        window_seconds: Correlation window in seconds, forwarded to the engine.

    Returns:
        A frozen ``PipelineResult``. Repeated runs on the same file are equal.
    """
    replay = replay_jsonl(Path(path))
    return analyse_events(
        replay.events,
        source_name=replay.source_name,
        issues=replay.issues,
        records_seen=replay.records_seen,
        window_seconds=window_seconds,
    )


def analyse_events(
    events: Sequence[NormalizedEvent],
    *,
    source_name: str,
    issues: Sequence[ReplayIssue] = (),
    records_seen: int | None = None,
    window_seconds: int = CORRELATION_WINDOW_SECONDS,
) -> PipelineResult:
    """Run every analysis step on already-replayed events, with no file access.

    Steps: ``correlate_events`` → ``detect_drift`` for each valid first-seen
    event → ``build_incidents`` → ``recommend_actions`` for each incident record
    → ``initial_environment``. Isolated findings never receive recommendations.

    Args:
        events: Normalized events in file order.
        source_name: Name recorded on the result (the scenario file name).
        issues: Replay issues to carry on the result unchanged.
        records_seen: Non-empty source rows; defaults to ``len(events)``.
        window_seconds: Correlation window in seconds, forwarded to the engine.

    Returns:
        A frozen ``PipelineResult``. Equal inputs give equal results.
    """
    event_tuple = tuple(events)
    report = correlate_events(event_tuple, window_seconds=window_seconds)

    invalid_ids = {entry.event_id for entry in report.invalid_events}
    alerts = tuple(
        sorted(
            (
                alert
                for event_id, event in _first_seen(event_tuple).items()
                if event_id not in invalid_ids
                for alert in detect_drift(event)
            ),
            key=lambda alert: (alert.created_at, alert.alert_id),
        )
    )

    built = build_incidents(report, event_tuple, alerts)
    recommendations = tuple(
        action
        for record in built.incidents
        for action in recommend_actions(record.incident, record.event_types)
    )
    environment = initial_environment(
        event_tuple, [record.incident for record in built.incidents]
    )

    return PipelineResult(
        source_name=source_name,
        events=event_tuple,
        issues=tuple(issues),
        records_seen=len(event_tuple) if records_seen is None else records_seen,
        alerts=alerts,
        report=report,
        incidents=built.incidents,
        findings=built.findings,
        recommendations=recommendations,
        initial_environment=environment,
        window_seconds=window_seconds,
    )


def _plain_json(value: object) -> object:
    """Copy nested mappings and sequences into ``dict`` and ``list`` for ``json.dumps``."""
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_json(item) for item in value]
    return value


def export_incident(
    result: PipelineResult,
    incident_id: str,
    audit: Sequence[Mapping[str, object]] = (),
) -> str:
    """Return a deterministic JSON export of one incident and its evidence.

    The payload holds the note "correlated, not proven", ``simulation_only``
    true, the incident, its correlation result, its evidence events in evidence
    order, its alerts, its recommendations and ``audit_history``: the supplied
    ``AuditEntry.as_json()`` dicts in the order given. Keys are sorted and no
    clock is read, so equal inputs give byte-identical text.

    Raises:
        LookupError: No incident in ``result`` has ``incident_id``.
    """
    record = result.incident(incident_id)
    lookup = _first_seen(result.events)
    payload: dict[str, object] = {
        "note": CORRELATED_NOT_PROVEN,
        "simulation_only": True,
        "incident": record.incident.model_dump(mode="json"),
        "correlation": record.correlation.model_dump(mode="json"),
        "evidence_events": [
            lookup[event_id].model_dump(mode="json")
            for event_id in record.incident.evidence_event_ids
        ],
        "alerts": [alert.model_dump(mode="json") for alert in record.alerts],
        "recommendations": [
            action.model_dump(mode="json")
            for action in result.recommendations_for(incident_id)
        ],
        "audit_history": [_plain_json(entry) for entry in audit],
    }
    return json.dumps(payload, indent=2, sort_keys=True)
