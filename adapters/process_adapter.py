"""Process telemetry adapter interface.

This module maps an explicitly scoped process observation into the common raw event shape.
It does not implement severity scoring or incident correlation.
"""

from collections.abc import Mapping


def collect_process_observation(
    *,
    host_id: str,
    service_id: str,
    process_id: str,
) -> Mapping[str, object]:
    """Collect one process observation after SPEC-03 defines the source mapping."""
    raise NotImplementedError("Implement safe process observation mapping under SPEC-03.")
