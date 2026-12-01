"""Network telemetry adapter interface.

Network observations must retain an explicit host, service, and process mapping.
"""

from collections.abc import Mapping


def collect_network_observation(
    *,
    host_id: str,
    service_id: str,
    process_id: str,
) -> Mapping[str, object]:
    """Collect one network observation after SPEC-03 defines the source mapping."""
    raise NotImplementedError("Implement safe network observation mapping under SPEC-03.")
