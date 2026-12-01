"""Service heartbeat adapter interface.

Heartbeat observations use an explicit service-to-process mapping from configuration.
"""

from collections.abc import Mapping


def collect_heartbeat_observation(
    *,
    host_id: str,
    service_id: str,
    process_id: str,
) -> Mapping[str, object]:
    """Collect one heartbeat observation after SPEC-03 defines the source mapping."""
    raise NotImplementedError("Implement safe heartbeat mapping under SPEC-03.")
