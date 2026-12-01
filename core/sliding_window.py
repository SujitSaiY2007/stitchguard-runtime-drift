"""Event-time sliding-window contract."""

from core.event_schema import NormalizedEvent


class SlidingWindow:
    """Bounded, deterministic event-time window for normalized observations."""

    def __init__(self, window_seconds: int = 60) -> None:
        """Create a window with a positive duration."""
        if window_seconds < 1:
            raise ValueError("window_seconds must be positive")
        self.window_seconds = window_seconds

    def add(self, event: NormalizedEvent) -> tuple[NormalizedEvent, ...]:
        """Add an event and return the current event-time window.

        Implement ordering, retention, and equal-timestamp tie-breaking under SPEC-04.
        """
        raise NotImplementedError("Implement event-time retention under SPEC-04.")

    def snapshot(self) -> tuple[NormalizedEvent, ...]:
        """Return an immutable snapshot of currently retained observations."""
        raise NotImplementedError("Implement immutable window snapshots under SPEC-04.")
