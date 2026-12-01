"""Strict Pydantic v2 contracts for normalized events and incident records."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    field_validator,
    model_validator,
)

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
EventScalar = StrictBool | StrictInt | StrictFloat | StrictStr
AttributeScalar = EventScalar | None


class EventType(StrEnum):
    """Supported normalized telemetry source types."""

    PROCESS = "process"
    NETWORK = "network"
    HEARTBEAT = "heartbeat"


class Severity(StrEnum):
    """Operational severity labels."""

    INFO = "info"
    WARNING = "warning"
    HIGH = "high"
    CRITICAL = "critical"


class IncidentStatus(StrEnum):
    """Lifecycle states for a reconstructed incident."""

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class ActionStatus(StrEnum):
    """Lifecycle states for an application-level simulated action."""

    PROPOSED = "proposed"
    APPROVED = "approved"
    SIMULATED = "simulated"
    REJECTED = "rejected"


class ActionType(StrEnum):
    """Supported non-destructive response rehearsal actions."""

    ISOLATE_SERVICE = "isolate_service"
    PAUSE_INGESTION = "pause_ingestion"
    PRESERVE_EVIDENCE = "preserve_evidence"


class DomainModel(BaseModel):
    """Shared strict configuration for externally exchanged domain records."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
        validate_assignment=True,
    )


def _require_utc(value: datetime) -> datetime:
    """Reject naive/non-UTC datetimes and return an explicit UTC value."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must be timezone-aware and use a zero UTC offset")
    return value.astimezone(timezone.utc)


def _validate_scalar_mapping(value: dict[str, object]) -> dict[str, object]:
    """Require non-empty mapping keys and finite floating-point measurements."""
    for key, item in value.items():
        if not key or not key.strip():
            raise ValueError("mapping keys must be non-empty")
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError(f"mapping value for {key!r} must be finite")
    return value


class NormalizedEvent(DomainModel):
    """One source observation normalized to the StitchGuard event contract."""

    event_id: Identifier
    event_type: EventType
    source: Identifier
    timestamp: datetime
    host_id: Identifier
    service_id: Identifier
    process_id: Identifier
    metrics: dict[Identifier, EventScalar] = Field(default_factory=dict)
    attributes: dict[Identifier, AttributeScalar] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def timestamp_is_utc(cls, value: datetime) -> datetime:
        """Require UTC at the normalized boundary."""
        return _require_utc(value)

    @field_validator("metrics", "attributes")
    @classmethod
    def mapping_is_safe(cls, value: dict[str, object]) -> dict[str, object]:
        """Reject empty keys and non-finite floating point values."""
        return _validate_scalar_mapping(value)


class DriftAlert(DomainModel):
    """Explainable output from one configured drift rule."""

    alert_id: Identifier
    rule_id: Identifier
    title: Identifier
    description: str
    severity: Severity
    source_type: EventType
    observed_value: float = Field(allow_inf_nan=False)
    baseline_value: float = Field(allow_inf_nan=False)
    deviation_score: float = Field(ge=0, allow_inf_nan=False)
    event_ids: list[Identifier] = Field(min_length=1)
    created_at: datetime
    host_id: Identifier
    service_id: Identifier
    process_id: Identifier

    @field_validator("created_at")
    @classmethod
    def created_at_is_utc(cls, value: datetime) -> datetime:
        """Require UTC creation timestamps."""
        return _require_utc(value)

    @field_validator("event_ids")
    @classmethod
    def alert_event_ids_are_unique(cls, value: list[str]) -> list[str]:
        """Prevent duplicate evidence references in an alert."""
        if len(value) != len(set(value)):
            raise ValueError("event_ids must be unique")
        return value


class CorrelatedIncident(DomainModel):
    """Evidence-linked incident hypothesis; correlation is not causal proof."""

    incident_id: Identifier
    title: Identifier
    severity: Severity
    status: IncidentStatus = IncidentStatus.OPEN
    start_time: datetime
    end_time: datetime
    host_id: Identifier
    service_id: Identifier
    process_id: Identifier
    evidence_event_ids: list[Identifier] = Field(min_length=2)
    alert_ids: list[Identifier] = Field(default_factory=list)
    correlation_window_seconds: int = Field(default=60, ge=1, le=300)
    explanation: Identifier
    causal_status: Literal["unproven"] = "unproven"

    @field_validator("start_time", "end_time")
    @classmethod
    def incident_times_are_utc(cls, value: datetime) -> datetime:
        """Require UTC incident boundaries."""
        return _require_utc(value)

    @field_validator("evidence_event_ids", "alert_ids")
    @classmethod
    def evidence_ids_are_unique(cls, value: list[str]) -> list[str]:
        """Keep incident evidence references deterministic and non-duplicated."""
        if len(value) != len(set(value)):
            raise ValueError("evidence identifiers must be unique")
        return value

    @model_validator(mode="after")
    def validate_interval(self) -> CorrelatedIncident:
        """Reject invalid incident intervals."""
        if self.end_time < self.start_time:
            raise ValueError("end_time must be greater than or equal to start_time")
        return self


class ContainmentAction(DomainModel):
    """Auditable application-only response rehearsal; never a host command."""

    action_id: Identifier
    incident_id: Identifier
    action_type: ActionType
    status: ActionStatus = ActionStatus.PROPOSED
    mode: Literal["simulation"] = "simulation"
    created_at: datetime
    executed_at: datetime | None = None
    requested_by: Identifier
    rationale: Identifier
    outcome: str | None = None
    audit_details: dict[Identifier, AttributeScalar] = Field(default_factory=dict)

    @field_validator("created_at", "executed_at")
    @classmethod
    def action_times_are_utc(cls, value: datetime | None) -> datetime | None:
        """Validate UTC timestamps when present."""
        return _require_utc(value) if value is not None else None

    @field_validator("audit_details")
    @classmethod
    def audit_mapping_is_safe(
        cls, value: dict[str, AttributeScalar]
    ) -> dict[str, AttributeScalar]:
        """Require a well-formed audit detail mapping."""
        checked = _validate_scalar_mapping(value)
        return checked  # type: ignore[return-value]

    @model_validator(mode="after")
    def validate_simulation_state(self) -> ContainmentAction:
        """Require an execution timestamp for a completed simulation."""
        if self.status == ActionStatus.SIMULATED and self.executed_at is None:
            raise ValueError("a simulated action requires executed_at")
        if self.executed_at is not None and self.executed_at < self.created_at:
            raise ValueError("executed_at cannot precede created_at")
        return self
