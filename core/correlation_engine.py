"""Cross-source correlation policy interface."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import TypeVar

from pydantic import Field

from config import CORRELATION_WINDOW_SECONDS
from core.baseline_detector import DEFAULT_BASELINE_RULES, BaselineRule, detect_drift
from core.event_schema import (
    DomainModel,
    DriftAlert,
    Identifier,
    NormalizedEvent,
    Severity,
)


class Conflict(DomainModel):
    """Record of a duplicate event_id whose payload differs from the first occurrence."""

    event_id: str
    differing_fields: tuple[str, ...]
    rejected_position: int = Field(ge=0)


class InvalidEventEntry(DomainModel):
    """An event excluded because a required metric value is not an int or float."""

    event_id: Identifier
    reason: str


class TimeDelta(DomainModel):
    """Elapsed Event_Time between two evidence events, in seconds."""

    earlier_event_id: Identifier
    later_event_id: Identifier
    delta_seconds: float = Field(ge=0, allow_inf_nan=False)


class SharedKey(DomainModel):
    """One shared entity key (host_id, service_id or process_entity) and its value."""

    key: Identifier
    value: Identifier


class CorrelationResult(DomainModel):
    """One explainable, immutable correlation group."""

    group_id: Identifier
    severity: Severity
    sources: tuple[Identifier, ...]
    event_ids: tuple[Identifier, ...]
    alert_ids: tuple[Identifier, ...]
    shared_keys: tuple[SharedKey, ...]
    window_start: datetime
    window_end: datetime
    time_deltas: tuple[TimeDelta, ...]
    rule_ids: tuple[Identifier, ...]
    explanations: tuple[str, ...]
    window_seconds: int = Field(ge=1)

    def shared_keys_mapping(self) -> Mapping[str, str]:
        """Return a read-only key-to-value view of ``shared_keys``."""
        return MappingProxyType({item.key: item.value for item in self.shared_keys})


class CorrelationReport(DomainModel):
    """Batch correlation output; every list field is always present."""

    results: tuple[CorrelationResult, ...] = ()
    late_events: tuple[Identifier, ...] = ()
    conflicts: tuple[Conflict, ...] = ()
    invalid_events: tuple[InvalidEventEntry, ...] = ()


def differing_field_names(
    first: NormalizedEvent, other: NormalizedEvent
) -> tuple[str, ...]:
    """Return the sorted names of fields whose values differ between two events."""
    return tuple(
        sorted(
            name
            for name in NormalizedEvent.model_fields
            if getattr(first, name) != getattr(other, name)
        )
    )



_Model = TypeVar("_Model", NormalizedEvent, DriftAlert)


def _deduplicate(
    items: Sequence[_Model], id_field: str
) -> tuple[dict[str, _Model], list[Conflict]]:
    """Keep the first item per ID; record a Conflict for differing duplicates.

    ``rejected_position`` is the 0-based position of the rejected item in the input.
    Identical duplicates are ignored silently.
    """
    kept: dict[str, _Model] = {}
    conflicts: list[Conflict] = []
    for position, item in enumerate(items):
        item_id = getattr(item, id_field)
        first = kept.get(item_id)
        if first is None:
            kept[item_id] = item
        elif first != item:
            fields = tuple(
                sorted(
                    name
                    for name in type(item).model_fields
                    if getattr(first, name) != getattr(item, name)
                )
            )
            conflicts.append(
                Conflict(
                    event_id=item_id,
                    differing_fields=fields,
                    rejected_position=position,
                )
            )
    return kept, conflicts


def _classify_events(
    events: Mapping[str, NormalizedEvent], rules: tuple[BaselineRule, ...]
) -> tuple[dict[str, NormalizedEvent], dict[str, list[DriftAlert]], list[InvalidEventEntry]]:
    """Run the detector once per event; split valid events from invalid ones."""
    valid: dict[str, NormalizedEvent] = {}
    derived: dict[str, list[DriftAlert]] = {}
    invalid: list[InvalidEventEntry] = []
    for event_id, event in events.items():
        try:
            derived[event_id] = detect_drift(event, rules)
        except ValueError as error:
            invalid.append(InvalidEventEntry(event_id=event_id, reason=str(error)))
        else:
            valid[event_id] = event
    return valid, derived, invalid


_ALERTING_SEVERITIES = frozenset({Severity.WARNING, Severity.CRITICAL})


@dataclass
class _Group:
    """Mutable group under construction; consumed by result assembly (task 4.4)."""

    host_id: str
    start: datetime
    events: list[NormalizedEvent] = field(default_factory=list)
    services: set[str] = field(default_factory=set)
    entities: set[str] = field(default_factory=set)


def _process_entity(
    event: NormalizedEvent, process_map: Mapping[tuple[str, str], str] | None
) -> str:
    """Resolve the event's process entity; unmapped ``process_id`` maps to itself."""
    if process_map is None:
        return event.process_id
    return process_map.get((event.host_id, event.process_id), event.process_id)


def _form_groups(
    sorted_events: Sequence[NormalizedEvent],
    window_seconds: int,
    process_map: Mapping[tuple[str, str], str] | None,
) -> list[_Group]:
    """Attach each event to the first linked group within the window, else start one.

    ``sorted_events`` must be ordered by ``(timestamp, event_id)``.
    """
    limit = timedelta(seconds=window_seconds)
    groups: list[_Group] = []
    for event in sorted_events:
        entity = _process_entity(event, process_map)
        target = next(
            (
                group
                for group in groups
                if group.host_id == event.host_id
                and (event.service_id in group.services or entity in group.entities)
                and event.timestamp - group.start <= limit
            ),
            None,
        )
        if target is None:
            target = _Group(host_id=event.host_id, start=event.timestamp)
            groups.append(target)
        target.events.append(event)
        target.services.add(event.service_id)
        target.entities.add(entity)
    return groups


ENTITY_LINK_RULE_ID = "CORR-ENTITY-LINK"
SEVERITY_LADDER_RULE_ID = "CORR-SEVERITY-LADDER"


def _ladder_severity(source_count: int, has_critical: bool) -> Severity:
    """Map distinct source count and critical presence to a group severity."""
    if source_count >= 3:
        return Severity.CRITICAL
    if source_count == 2:
        return Severity.CRITICAL if has_critical else Severity.HIGH
    return Severity.WARNING


def _explain_keys(shared_keys: Sequence[SharedKey]) -> str:
    """Explain which entity keys the grouped events share."""
    shared = " and ".join(f"{item.key}={item.value}" for item in shared_keys)
    return f"These events are correlated because they share {shared}."


def _explain_sources(sources: Sequence[str]) -> str:
    """Explain which sources alerted."""
    names = ", ".join(sources)
    noun = "source" if len(sources) == 1 else "sources"
    return f"The correlated alerts came from {len(sources)} distinct {noun}: {names}."


def _explain_severity(
    severity: Severity, source_count: int, has_critical: bool
) -> str:
    """Explain why the severity was assigned, without claiming causation."""
    if source_count >= 3:
        reason = "three or more distinct sources alerted together"
    elif source_count == 2 and has_critical:
        reason = "two distinct sources alerted and at least one alert is critical"
    elif source_count == 2:
        reason = "two distinct sources alerted and none of the alerts is critical"
    else:
        reason = "only one source alerted, so a single noisy sensor stays at warning"
    return (
        f"The probable severity is {severity.value} because {reason}; "
        "this is a correlated hypothesis and not proof of the origin of the problem."
    )


def _linked(
    earlier: NormalizedEvent,
    later: NormalizedEvent,
    process_map: Mapping[tuple[str, str], str] | None,
) -> bool:
    """Return True when two events share an Entity_Link."""
    return earlier.host_id == later.host_id and (
        earlier.service_id == later.service_id
        or _process_entity(earlier, process_map) == _process_entity(later, process_map)
    )


def _build_result(
    group: _Group,
    alerts: Sequence[DriftAlert],
    window_seconds: int,
    process_map: Mapping[tuple[str, str], str] | None,
) -> CorrelationResult:
    """Assemble the frozen, explainable result for one evidence group."""
    members = sorted(group.events, key=lambda e: (e.timestamp, e.event_id))
    member_ids = {event.event_id for event in members}
    member_alerts = [
        alert for alert in alerts if any(i in member_ids for i in alert.event_ids)
    ]
    sources = tuple(sorted({event.source for event in members}))
    has_critical = any(a.severity == Severity.CRITICAL for a in member_alerts)
    severity = _ladder_severity(len(sources), has_critical)

    first = members[0]
    window_start, window_end = first.timestamp, members[-1].timestamp

    shared: list[SharedKey] = [SharedKey(key="host_id", value=first.host_id)]
    if len({event.service_id for event in members}) == 1:
        shared.append(SharedKey(key="service_id", value=first.service_id))
    entities = {_process_entity(event, process_map) for event in members}
    if len(entities) == 1:
        shared.append(SharedKey(key="process_entity", value=next(iter(entities))))
    shared_keys = tuple(sorted(shared, key=lambda item: item.key))

    deltas: list[TimeDelta] = []
    for index in range(1, len(members)):
        later = members[index]
        earlier = next(
            (
                members[j]
                for j in range(index - 1, -1, -1)
                if _linked(members[j], later, process_map)
            ),
            None,
        )
        if earlier is not None:
            deltas.append(
                TimeDelta(
                    earlier_event_id=earlier.event_id,
                    later_event_id=later.event_id,
                    delta_seconds=(later.timestamp - earlier.timestamp).total_seconds(),
                )
            )

    rule_ids = tuple(
        sorted(
            {ENTITY_LINK_RULE_ID, SEVERITY_LADDER_RULE_ID}
            | {alert.rule_id for alert in member_alerts}
        )
    )
    explanations = (
        _explain_keys(shared_keys),
        _explain_sources(sources),
        _explain_severity(severity, len(sources), has_critical),
    )
    return CorrelationResult(
        group_id=f"{first.event_id}:{window_start.isoformat()}",
        severity=severity,
        sources=sources,
        event_ids=tuple(event.event_id for event in members),
        alert_ids=tuple(sorted({alert.alert_id for alert in member_alerts})),
        shared_keys=shared_keys,
        window_start=window_start,
        window_end=window_end,
        time_deltas=tuple(deltas),
        rule_ids=rule_ids,
        explanations=explanations,
        window_seconds=window_seconds,
    )


def correlate_events(
    events: Sequence[NormalizedEvent],
    alerts: Sequence[DriftAlert] | None = None,
    *,
    window_seconds: int = CORRELATION_WINDOW_SECONDS,
    process_map: Mapping[tuple[str, str], str] | None = None,
    rules: tuple[BaselineRule, ...] = DEFAULT_BASELINE_RULES,
) -> CorrelationReport:
    """Correlate events into explainable groups.

    Currently implements input de-duplication, invalid-event handling and
    effective-alert selection. Grouping and severity assembly (tasks 4.3, 4.4)
    extend the marked section below; ``results`` is empty until then.

    Args:
        events: Normalized events in any order.
        alerts: Supplied alerts, or ``None`` to derive them with the detector.
        window_seconds: Correlation window in seconds; must be at least 1.
        process_map: Optional ``(host_id, process_id)`` to process-entity map.
        rules: Baseline rules forwarded to the detector.

    Raises:
        ValueError: ``window_seconds`` is less than 1.
    """
    if window_seconds < 1:
        raise ValueError(f"window_seconds must be at least 1, got {window_seconds}")

    unique_events, event_conflicts = _deduplicate(events, "event_id")
    valid_events, derived_alerts, invalid_entries = _classify_events(unique_events, rules)

    if alerts is None:
        effective_alerts = {
            alert.alert_id: alert
            for event_alerts in derived_alerts.values()
            for alert in event_alerts
        }
        alert_conflicts: list[Conflict] = []
    else:
        unique_alerts, alert_conflicts = _deduplicate(alerts, "alert_id")
        # Drop alerts that reference invalid events or events outside the input.
        effective_alerts = {
            alert_id: alert
            for alert_id, alert in unique_alerts.items()
            if all(event_id in valid_events for event_id in alert.event_ids)
        }

    # Task 4.3: alerting-event selection, late events and group formation.
    # Task 4.4 turns ``groups`` into ``results`` (severity and derived fields).
    alerting_ids = {
        event_id
        for alert in effective_alerts.values()
        if alert.severity in _ALERTING_SEVERITIES
        for event_id in alert.event_ids
    }
    alerting_events = sorted(
        (valid_events[event_id] for event_id in alerting_ids),
        key=lambda e: (e.timestamp, e.event_id),
    )

    late_event_ids: tuple[str, ...] = ()
    if valid_events:
        latest = max(event.timestamp for event in valid_events.values())
        cutoff = latest - timedelta(seconds=window_seconds)
        late_event_ids = tuple(
            sorted(e.event_id for e in alerting_events if e.timestamp < cutoff)
        )

    groups = _form_groups(alerting_events, window_seconds, process_map)
    results = sorted(
        (
            _build_result(
                group, tuple(effective_alerts.values()), window_seconds, process_map
            )
            for group in groups
        ),
        key=lambda r: (r.window_start, r.event_ids[0]),
    )

    return CorrelationReport(
        results=tuple(results),
        late_events=late_event_ids,
        conflicts=tuple(
            sorted(
                [*event_conflicts, *alert_conflicts],
                key=lambda c: (c.event_id, c.rejected_position),
            )
        ),
        invalid_events=tuple(sorted(invalid_entries, key=lambda e: e.event_id)),
    )
