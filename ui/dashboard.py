"""Command-center dashboard rendering interface."""

from collections.abc import Sequence

from core.event_schema import NormalizedEvent


def render_dashboard(events: Sequence[NormalizedEvent]) -> None:
    """Render source status and runtime summaries from domain data.

    Keep detection and correlation decisions outside the presentation layer.
    """
    raise NotImplementedError("Implement the command-center view under SPEC-01 and SPEC-05.")
