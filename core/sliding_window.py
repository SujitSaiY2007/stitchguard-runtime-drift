"""Event-time sliding-window contract."""

from datetime import datetime, timedelta

from core.correlation_engine import Conflict, differing_field_names
from core.event_schema import NormalizedEvent


class SlidingWindow:
    """Bounded, deterministic event-time window for normalized observations."""

    def __init__(self, window_seconds: int = 60) -> None:
        """Create a window with a positive duration."""
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1")
        self.window_seconds = window_seconds
        self._retained: dict[str, NormalizedEvent] = {}
        self._watermark: datetime | None = None
        self._late: list[NormalizedEvent] = []
        self._conflicts: list[Conflict] = []
        self._add_count = 0

    def add(self, event: NormalizedEvent) -> tuple[NormalizedEvent, ...]:
        """Add an event and return the current event-time window."""
        position = self._add_count
        self._add_count += 1

        if self._watermark is None or event.timestamp > self._watermark:
            self._watermark = event.timestamp
        lower_bound = self._watermark - timedelta(seconds=self.window_seconds)

        first = self._retained.get(event.event_id)
        if first is not None:
            if event.model_dump() != first.model_dump():
                self._conflicts.append(
                    Conflict(
                        event_id=event.event_id,
                        differing_fields=differing_field_names(first, event),
                        rejected_position=position,
                    )
                )
        elif event.timestamp < lower_bound:
            self._late.append(event)
        else:
            self._retained[event.event_id] = event

        self._retained = {
            event_id: kept
            for event_id, kept in self._retained.items()
            if kept.timestamp >= lower_bound
        }
        return self.snapshot()

    def snapshot(self) -> tuple[NormalizedEvent, ...]:
        """Return an immutable snapshot of currently retained observations."""
        return tuple(
            sorted(self._retained.values(), key=lambda e: (e.timestamp, e.event_id))
        )

    @property
    def late_events(self) -> tuple[NormalizedEvent, ...]:
        """Events rejected as earlier than the watermark minus the window duration."""
        return tuple(self._late)

    @property
    def conflicts(self) -> tuple[Conflict, ...]:
        """Duplicate-ID events whose payload differed from the first occurrence."""
        return tuple(self._conflicts)
