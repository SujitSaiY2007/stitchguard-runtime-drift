"""Incident and isolated-finding construction from correlation results.

Every output is a correlation hypothesis. HIGH and CRITICAL results become
``IncidentRecord`` values that describe a probable sequence of correlated
evidence; WARNING results become ``IsolatedFinding`` values that are never
escalated. No text produced here claims that one event produced another: a
guard rejects any title or explanation that matches ``FORBIDDEN_WORDING``.

The builder is pure. It reads no clock, performs no I/O and holds no
module-level mutable state, so equal input always yields equal output.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import Field, field_validator

from core.correlation_engine import CorrelationReport, CorrelationResult, SharedKey
from core.event_schema import (
    CorrelatedIncident,
    DomainModel,
    DriftAlert,
    EventType,
    Identifier,
    IncidentStatus,
    NormalizedEvent,
    Severity,
)

__all__ = [
    "CORRELATED_NOT_PROVEN",
    "FORBIDDEN_WORDING",
    "ISOLATED_LABEL",
    "LANE_ORDER",
    "MAX_INCIDENT_WINDOW_SECONDS",
    "SEQUENCE_PREFIX",
    "CrossLaneLink",
    "IncidentBuildResult",
    "IncidentRecord",
    "IsolatedFinding",
    "SequenceStep",
    "build_incidents",
    "contains_forbidden_wording",
    "isolated_signal_text",
]

# Whole-word, case-insensitive. "because" does not match: "be" is joined to
# "cause" without a word boundary.
FORBIDDEN_WORDING: re.Pattern[str] = re.compile(
    r"\b(?:caus(?:e|ed|es|ing)|root\s+cause)\b", re.IGNORECASE
)
CORRELATED_NOT_PROVEN = "correlated, not proven"
ISOLATED_LABEL = "isolated signal, not escalated"
SEQUENCE_PREFIX = "Probable sequence (correlated, not proven): "

# Fixed swimlane order; also breaks ties between sequence steps that share a timestamp.
LANE_ORDER: tuple[EventType, ...] = (
    EventType.PROCESS,
    EventType.NETWORK,
    EventType.HEARTBEAT,
)

# Upper bound of ``CorrelatedIncident.correlation_window_seconds``, in seconds.
MAX_INCIDENT_WINDOW_SECONDS = 300

_ID_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
_INCIDENT_SEVERITIES = frozenset({Severity.HIGH, Severity.CRITICAL})


def _require_utc(value: datetime) -> datetime:
    """Reject naive or non-UTC datetimes and return an explicit UTC value."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be timezone-aware and use a zero UTC offset")
    return value.astimezone(timezone.utc)


class SequenceStep(DomainModel):
    """One step of the probable sequence: the first event of one event type."""

    event_type: EventType
    first_event_id: Identifier
    first_seen: datetime
    offset_seconds: float = Field(ge=0, allow_inf_nan=False)
    """Seconds since the previous step's ``first_seen``; 0.0 for the first step."""

    @field_validator("first_seen")
    @classmethod
    def first_seen_is_utc(cls, value: datetime) -> datetime:
        """Require UTC event time."""
        return _require_utc(value)


class CrossLaneLink(DomainModel):
    """A time delta between two events of different types in one correlation group."""

    group_id: Identifier
    earlier_event_id: Identifier
    later_event_id: Identifier
    earlier_type: EventType
    later_type: EventType
    delta_seconds: float = Field(ge=0, allow_inf_nan=False)


class IncidentRecord(DomainModel):
    """A ``CorrelatedIncident`` with the evidence detail the UI and export need."""

    incident: CorrelatedIncident
    correlation: CorrelationResult
    event_types: tuple[EventType, ...]
    """Distinct evidence event types in probable-sequence order."""
    alerts: tuple[DriftAlert, ...]
    """Member alerts, sorted by ``alert_id``."""
    sequence: tuple[SequenceStep, ...]
    cross_lane_links: tuple[CrossLaneLink, ...]


class IsolatedFinding(DomainModel):
    """A single-source WARNING signal. It is shown but never escalated to an incident."""

    finding_id: Identifier
    label: Literal["isolated signal, not escalated"] = "isolated signal, not escalated"
    severity: Literal[Severity.WARNING] = Severity.WARNING
    event_ids: tuple[Identifier, ...]
    alert_ids: tuple[Identifier, ...]
    sources: tuple[Identifier, ...]
    event_types: tuple[EventType, ...]
    shared_keys: tuple[SharedKey, ...]
    rule_ids: tuple[Identifier, ...]
    window_start: datetime
    window_end: datetime
    alerts: tuple[DriftAlert, ...]
    cross_lane_links: tuple[CrossLaneLink, ...]
    explanation: Identifier
    """The Isolated_Signal_Text only; the engine's explanations are never copied here."""

    @field_validator("window_start", "window_end")
    @classmethod
    def window_is_utc(cls, value: datetime) -> datetime:
        """Require UTC event time."""
        return _require_utc(value)


class IncidentBuildResult(DomainModel):
    """Output of ``build_incidents``."""

    incidents: tuple[IncidentRecord, ...] = ()
    """Sorted by ``(incident.start_time, incident.incident_id)``."""
    findings: tuple[IsolatedFinding, ...] = ()
    """Sorted by ``(window_start, finding_id)``."""


def contains_forbidden_wording(text: str) -> bool:
    """Return True when ``text`` contains Forbidden_Wording ("cause" forms, "root cause")."""
    return FORBIDDEN_WORDING.search(text) is not None


def isolated_signal_text(sources: Sequence[str], present: Iterable[EventType]) -> str:
    """Return the Isolated_Signal_Text for a finding.

    ``missing`` lists the lanes absent from ``present`` in lane order, joined
    with " or ". When every lane is present the text says no other source
    corroborates the signal instead.
    """
    present_types = set(present)
    missing = [lane.value for lane in LANE_ORDER if lane not in present_types]
    noun = "source" if len(sources) == 1 else "sources"
    head = f"Isolated signal: {len(sources)} {noun} ({', '.join(sources)}), "
    if missing:
        return head + f"no corroborating {' or '.join(missing)} evidence. Not escalated."
    return head + "no corroborating evidence from another source. Not escalated."


def _format_time(value: datetime) -> str:
    """Render a UTC timestamp as ISO 8601 with a ``Z`` suffix."""
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _id_stamp(value: datetime) -> str:
    """Render a UTC timestamp as ``YYYYMMDDTHHMMSSZ`` for incident and finding IDs."""
    return value.astimezone(timezone.utc).strftime(_ID_STAMP_FORMAT)


def _event_key(event: NormalizedEvent) -> tuple[datetime, str]:
    """Deterministic evidence order: ``(timestamp, event_id)``."""
    return event.timestamp, event.event_id


def _dominant(values: Iterable[str]) -> str:
    """Return the most frequent value; ties go to the alphabetically first value."""
    counts = Counter(values)
    return min(counts, key=lambda value: (-counts[value], value))


def _ranked(counts: Mapping[str, int]) -> list[tuple[str, int]]:
    """Order values by count descending, then alphabetically."""
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def _entity_sentence(plural: str, counts: Mapping[str, int], keyed_to: str) -> str:
    """Name every distinct entity value with its evidence event count."""
    listing = ", ".join(
        f"{value} ({count} {'event' if count == 1 else 'events'})"
        for value, count in _ranked(counts)
    )
    return f"Evidence spans {len(counts)} {plural}: {listing}; incident keyed to {keyed_to}."


def _members(
    result: CorrelationResult, lookup: Mapping[str, NormalizedEvent]
) -> list[NormalizedEvent]:
    """Resolve the result's event IDs, in result order; raise on a missing ID."""
    members: list[NormalizedEvent] = []
    for event_id in result.event_ids:
        event = lookup.get(event_id)
        if event is None:
            raise ValueError(
                f"group {result.group_id}: evidence event {event_id} not in supplied events"
            )
        members.append(event)
    return members


def _sequence_steps(members: Sequence[NormalizedEvent]) -> tuple[SequenceStep, ...]:
    """Build one step per event type from the first event of that type.

    Steps are ordered by that first event's timestamp, with lane order breaking
    ties. ``offset_seconds`` is measured from the previous step.
    """
    firsts: dict[EventType, NormalizedEvent] = {}
    for event in sorted(members, key=_event_key):
        firsts.setdefault(event.event_type, event)
    ordered = sorted(
        firsts.values(),
        key=lambda event: (event.timestamp, LANE_ORDER.index(event.event_type)),
    )
    steps: list[SequenceStep] = []
    previous: datetime | None = None
    for event in ordered:
        offset = 0.0 if previous is None else (event.timestamp - previous).total_seconds()
        steps.append(
            SequenceStep(
                event_type=event.event_type,
                first_event_id=event.event_id,
                first_seen=event.timestamp,
                offset_seconds=offset,
            )
        )
        previous = event.timestamp
    return tuple(steps)


def _cross_lane_links(
    result: CorrelationResult, members_by_id: Mapping[str, NormalizedEvent]
) -> tuple[CrossLaneLink, ...]:
    """Keep the result's time deltas whose two events have different event types."""
    links: list[CrossLaneLink] = []
    for delta in result.time_deltas:
        earlier = members_by_id.get(delta.earlier_event_id)
        later = members_by_id.get(delta.later_event_id)
        if earlier is None or later is None:
            missing = delta.earlier_event_id if earlier is None else delta.later_event_id
            raise ValueError(
                f"group {result.group_id}: time delta references event {missing} "
                "outside the group's evidence"
            )
        if earlier.event_type != later.event_type:
            links.append(
                CrossLaneLink(
                    group_id=result.group_id,
                    earlier_event_id=earlier.event_id,
                    later_event_id=later.event_id,
                    earlier_type=earlier.event_type,
                    later_type=later.event_type,
                    delta_seconds=delta.delta_seconds,
                )
            )
    return tuple(links)


def _member_alerts(
    result: CorrelationResult, alert_lookup: Mapping[str, DriftAlert]
) -> tuple[DriftAlert, ...]:
    """Return the supplied alerts behind ``result.alert_ids``, sorted by ``alert_id``.

    IDs without a supplied alert stay in ``alert_ids`` but are left out here.
    """
    found = (
        alert_lookup[alert_id]
        for alert_id in dict.fromkeys(result.alert_ids)
        if alert_id in alert_lookup
    )
    return tuple(sorted(found, key=lambda alert: alert.alert_id))


def _guard_wording(group_id: str, field: str, text: str, *, allow_correlated: bool) -> None:
    """Refuse output whose interpolated identifiers introduce disallowed wording."""
    match = FORBIDDEN_WORDING.search(text)
    if match is not None:
        raise ValueError(
            f"group {group_id}: {field} would contain forbidden wording {match.group(0)!r}"
        )
    if not allow_correlated and "correlated" in text.lower():
        raise ValueError(f"group {group_id}: {field} of an isolated finding mentions 'correlated'")


def _sequence_text(steps: Sequence[SequenceStep]) -> str:
    """Render the probable sequence sentence."""
    parts: list[str] = []
    for index, step in enumerate(steps):
        when = _format_time(step.first_seen)
        if index == 0:
            parts.append(
                f"{step.event_type.value} drift first observed at {when} ({step.first_event_id})"
            )
        else:
            parts.append(
                f"{step.event_type.value} drift at {when} "
                f"({step.first_event_id}, +{step.offset_seconds:.1f} s)"
            )
    return SEQUENCE_PREFIX + "; then ".join(parts) + "."


def _build_incident(
    result: CorrelationResult,
    lookup: Mapping[str, NormalizedEvent],
    alert_lookup: Mapping[str, DriftAlert],
) -> IncidentRecord:
    """Turn one HIGH or CRITICAL result into an ``IncidentRecord``."""
    group_id = result.group_id
    if len(result.event_ids) < 2:
        raise ValueError(
            f"group {group_id}: an incident needs at least 2 evidence events, "
            f"got {len(result.event_ids)}"
        )
    if result.window_seconds > MAX_INCIDENT_WINDOW_SECONDS:
        raise ValueError(
            f"group {group_id}: window_seconds {result.window_seconds} exceeds the "
            f"incident limit of {MAX_INCIDENT_WINDOW_SECONDS}"
        )

    members = _members(result, lookup)
    hosts = {event.host_id for event in members}
    if len(hosts) != 1:
        raise ValueError(f"group {group_id}: evidence spans several hosts {sorted(hosts)}")
    host_id = next(iter(hosts))
    first = min(members, key=_event_key)

    service_counts = Counter(event.service_id for event in members)
    process_counts = Counter(event.process_id for event in members)
    service_id = _dominant(event.service_id for event in members)
    process_id = _dominant(
        event.process_id for event in members if event.service_id == service_id
    )

    steps = _sequence_steps(members)
    sentences = [_sequence_text(steps)]
    if len(service_counts) > 1:
        sentences.append(_entity_sentence("services", service_counts, service_id))
    if len(process_counts) > 1:
        sentences.append(_entity_sentence("processes", process_counts, process_id))
    sentences.extend(result.explanations)
    explanation = " ".join(sentences)

    source_count = len(result.sources)
    source_noun = "source" if source_count == 1 else "sources"
    title = (
        f"Correlated {result.severity.value} drift on {service_id} "
        f"across {source_count} {source_noun}"
    )
    _guard_wording(group_id, "title", title, allow_correlated=True)
    _guard_wording(group_id, "explanation", explanation, allow_correlated=True)

    incident = CorrelatedIncident(
        incident_id=f"INC-{first.event_id}-{_id_stamp(result.window_start)}",
        title=title,
        severity=result.severity,
        status=IncidentStatus.OPEN,
        start_time=result.window_start,
        end_time=result.window_end,
        host_id=host_id,
        service_id=service_id,
        process_id=process_id,
        evidence_event_ids=list(result.event_ids),
        alert_ids=list(result.alert_ids),
        correlation_window_seconds=result.window_seconds,
        explanation=explanation,
    )
    members_by_id = {event.event_id: event for event in members}
    return IncidentRecord(
        incident=incident,
        correlation=result,
        event_types=tuple(step.event_type for step in steps),
        alerts=_member_alerts(result, alert_lookup),
        sequence=steps,
        cross_lane_links=_cross_lane_links(result, members_by_id),
    )


def _build_finding(
    result: CorrelationResult,
    lookup: Mapping[str, NormalizedEvent],
    alert_lookup: Mapping[str, DriftAlert],
) -> IsolatedFinding:
    """Turn one WARNING result into an ``IsolatedFinding`` with the fixed wording."""
    group_id = result.group_id
    if not result.event_ids:
        raise ValueError(f"group {group_id}: a finding needs at least 1 evidence event")

    members = _members(result, lookup)
    first = min(members, key=_event_key)
    event_types = tuple(step.event_type for step in _sequence_steps(members))
    # Deliberately not ``result.explanations``: those say "These events are
    # correlated", which overstates a single-source signal.
    explanation = isolated_signal_text(result.sources, event_types)
    _guard_wording(group_id, "explanation", explanation, allow_correlated=False)

    members_by_id = {event.event_id: event for event in members}
    return IsolatedFinding(
        finding_id=f"FND-{first.event_id}-{_id_stamp(result.window_start)}",
        event_ids=result.event_ids,
        alert_ids=result.alert_ids,
        sources=result.sources,
        event_types=event_types,
        shared_keys=result.shared_keys,
        rule_ids=result.rule_ids,
        window_start=result.window_start,
        window_end=result.window_end,
        alerts=_member_alerts(result, alert_lookup),
        cross_lane_links=_cross_lane_links(result, members_by_id),
        explanation=explanation,
    )


def build_incidents(
    report: CorrelationReport,
    events: Sequence[NormalizedEvent],
    alerts: Sequence[DriftAlert] = (),
) -> IncidentBuildResult:
    """Build incident records and isolated findings from a correlation report.

    HIGH and CRITICAL results each yield one ``IncidentRecord``. WARNING results
    each yield one ``IsolatedFinding`` and never an incident. The first
    occurrence of a duplicated event or alert ID is used, which matches the
    correlation engine's de-duplication, so the order of ``events`` does not
    change the output.

    Args:
        report: Output of ``correlate_events``.
        events: The events the report was computed from, in any order.
        alerts: The ``DriftAlert`` records behind the reported alert IDs. IDs
            with no supplied alert are kept in ``alert_ids`` only.

    Returns:
        Incidents sorted by ``(start_time, incident_id)`` and findings sorted by
        ``(window_start, finding_id)``.

    Raises:
        ValueError: A result references an event that was not supplied; an
            incident result has fewer than 2 events or ``window_seconds`` above
            300; a result has ``INFO`` severity; or interpolated identifiers would
            put Forbidden_Wording into a title or explanation, or "correlated"
            into a finding explanation. Every message names the ``group_id``.
    """
    lookup: dict[str, NormalizedEvent] = {}
    for event in events:
        lookup.setdefault(event.event_id, event)
    alert_lookup: dict[str, DriftAlert] = {}
    for alert in alerts:
        alert_lookup.setdefault(alert.alert_id, alert)

    incidents: list[IncidentRecord] = []
    findings: list[IsolatedFinding] = []
    for result in report.results:
        if result.severity in _INCIDENT_SEVERITIES:
            incidents.append(_build_incident(result, lookup, alert_lookup))
        elif result.severity == Severity.WARNING:
            findings.append(_build_finding(result, lookup, alert_lookup))
        else:
            raise ValueError(
                f"group {result.group_id}: severity {result.severity.value} "
                "is not a correlation outcome"
            )

    return IncidentBuildResult(
        incidents=tuple(
            sorted(
                incidents,
                key=lambda record: (record.incident.start_time, record.incident.incident_id),
            )
        ),
        findings=tuple(
            sorted(findings, key=lambda finding: (finding.window_start, finding.finding_id))
        ),
    )
