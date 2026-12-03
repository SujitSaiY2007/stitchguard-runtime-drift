"""Scenario pipeline: one call from a JSONL file to everything the UI shows.

``run_scenario`` replays a scenario, derives drift alerts, correlates events,
builds incidents and isolated findings, recommends simulation-only actions for
incidents and builds the initial Simulated_Environment. ``PipelineResult.frame``
then filters that single, deterministic analysis to the first N events in file
order, so the UI never runs detection or correlation itself.

The module reads no clock, starts no timers and touches the file system only
through ``replay_jsonl``. It does not import Streamlit, Plotly or the storage
layer; audit entries reach ``export_incident`` as plain JSON-safe mappings.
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

    Alerts, incidents and findings appear only once all of their events are
    revealed. ``sutures`` holds every cross-lane link whose two events are
    revealed, even when the record that owns it is still incomplete, ordered by
    the later event's ``(timestamp, event_id)``.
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

    def frame(self, cursor: int) -> ReplayFrame:
        """Return the Replay_Frame after revealing the first ``cursor`` events.

        ``cursor`` is clamped to ``0..len(events)``. Events are revealed in file
        order. A record or alert is kept only when all of its events are revealed;
        a suture is kept when both of its events are revealed.
        """
        total = len(self.events)
        clamped = max(0, min(cursor, total))
        revealed_events = self.events[:clamped]
        revealed = {event.event_id for event in revealed_events}

        alerts = tuple(
            alert for alert in self.alerts if revealed.issuperset(alert.event_ids)
        )
        incidents = tuple(
            record
            for record in self.incidents
            if revealed.issuperset(record.incident.evidence_event_ids)
        )
        findings = tuple(
            finding for finding in self.findings if revealed.issuperset(finding.event_ids)
        )

        lookup = _first_seen(self.events)
        links = [
            link
            for owner in (*self.incidents, *self.findings)
            for link in owner.cross_lane_links
            if link.earlier_event_id in revealed and link.later_event_id in revealed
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
        return ReplayFrame(
            cursor=clamped,
            total=total,
            events=revealed_events,
            alerts=alerts,
            incidents=incidents,
            findings=findings,
            sutures=sutures,
            replay_time=replay_time,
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

    Steps: ``replay_jsonl`` → ``correlate_events`` → ``detect_drift`` for each
    valid first-seen event → ``build_incidents`` → ``recommend_actions`` for each
    incident record → ``initial_environment``. Isolated findings never receive
    recommendations.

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
    report = correlate_events(replay.events, window_seconds=window_seconds)

    invalid_ids = {entry.event_id for entry in report.invalid_events}
    alerts = tuple(
        sorted(
            (
                alert
                for event_id, event in _first_seen(replay.events).items()
                if event_id not in invalid_ids
                for alert in detect_drift(event)
            ),
            key=lambda alert: (alert.created_at, alert.alert_id),
        )
    )

    built = build_incidents(report, replay.events, alerts)
    recommendations = tuple(
        action
        for record in built.incidents
        for action in recommend_actions(record.incident, record.event_types)
    )
    environment = initial_environment(
        replay.events, [record.incident for record in built.incidents]
    )

    return PipelineResult(
        source_name=replay.source_name,
        events=replay.events,
        issues=replay.issues,
        records_seen=replay.records_seen,
        alerts=alerts,
        report=report,
        incidents=built.incidents,
        findings=built.findings,
        recommendations=recommendations,
        initial_environment=environment,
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
