"""Property test for the SQLite audit storage round trip (incident-autopsy-and-safe-response).

Each example draws up to three incidents with distinct IDs and the actions that
reference them (``incidents_with_actions`` repeats ``action_id`` values, one per
status change). Every incident is saved in a drawn order, and some are saved
again with a different status, so the upsert and the "most recently saved
first" order of ``list_incidents`` are exercised. The actions are then recorded
in an interleaved order with optional before and after states, and some are
recorded a second time. A fresh ``:memory:`` storage is created inside the test
body for every example.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

from hypothesis import given, settings
from hypothesis import strategies as st

from core.event_schema import ContainmentAction, CorrelatedIncident, IncidentStatus
from database.storage import SQLiteStorage
from tests.strategies_autopsy import environment_states, incidents_with_actions

MAX_INCIDENTS = 3
MAX_RESAVES = 3
MAX_REPEATED_RECORDINGS = 2

optional_states = st.one_of(st.none(), environment_states())


@dataclass(frozen=True)
class _Recording:
    action: ContainmentAction
    before_state: dict[str, object] | None
    after_state: dict[str, object] | None


@dataclass(frozen=True)
class _Case:
    saves: tuple[CorrelatedIncident, ...]
    recordings: tuple[_Recording, ...]


@st.composite
def _cases(draw: st.DrawFn) -> _Case:
    pairs = draw(
        st.lists(
            incidents_with_actions(),
            min_size=1,
            max_size=MAX_INCIDENTS,
            unique_by=lambda pair: pair[0].incident_id,
        )
    )
    stored = [incident for incident, _ in pairs]

    # Save each incident once, in a drawn order, then re-save some with a new status.
    saves = list(draw(st.permutations(stored)))
    for _ in range(draw(st.integers(min_value=0, max_value=MAX_RESAVES))):
        incident = draw(st.sampled_from(stored))
        status = draw(st.sampled_from(tuple(IncidentStatus)))
        saves.append(
            CorrelatedIncident.model_validate({**incident.model_dump(), "status": status})
        )

    actions = [action for _, incident_actions in pairs for action in incident_actions]
    recordings = [
        _Recording(action, draw(optional_states), draw(optional_states))
        for action in draw(st.permutations(actions))
    ]
    if recordings:
        # Record some snapshots again: each repeat must become a new audit entry.
        recordings.extend(
            draw(
                st.lists(
                    st.sampled_from(recordings), min_size=1, max_size=MAX_REPEATED_RECORDINGS
                )
            )
        )
    return _Case(saves=tuple(saves), recordings=tuple(recordings))


# Feature: incident-autopsy-and-safe-response, Property 4: Storage round trip
@settings(max_examples=50)
@given(case=_cases())
def test_storage_round_trip(case: _Case) -> None:
    """**Validates: Requirements 6.6, 6.7, 6.8, 6.9, 13.5**"""
    with SQLiteStorage(":memory:") as storage:
        storage.initialize()

        for incident in case.saves:
            storage.save_incident(incident)
        sequences = [
            storage.record_action(
                recording.action,
                before_state=recording.before_state,
                after_state=recording.after_state,
            )
            for recording in case.recordings
        ]

        # 6.6, 6.8: the last saved value of each ID comes back equal, most recent first.
        last_saved: dict[str, CorrelatedIncident] = {}
        last_position: dict[str, int] = {}
        for position, incident in enumerate(case.saves):
            last_saved[incident.incident_id] = incident
            last_position[incident.incident_id] = position
        for incident_id, incident in last_saved.items():
            assert storage.get_incident(incident_id) == incident
        expected_order = sorted(last_saved, key=last_position.__getitem__, reverse=True)
        assert storage.list_incidents() == [last_saved[i] for i in expected_order]

        # 6.7, 6.9: every recording is a new entry, in insertion order, equal to its input.
        entries = storage.list_actions()
        assert len(entries) == len(case.recordings)
        assert [entry.sequence for entry in entries] == sequences
        assert sequences == sorted(set(sequences))
        for entry, recording in zip(entries, case.recordings, strict=True):
            assert entry.action == recording.action
            for stored, original in (
                (entry.before_state, recording.before_state),
                (entry.after_state, recording.after_state),
            ):
                if original is None:
                    assert stored is None
                else:
                    assert isinstance(stored, MappingProxyType)
                    assert stored == original

        # Recording the same action_id twice yields two audit entries.
        for action_id in {recording.action.action_id for recording in case.recordings}:
            recorded = sum(r.action.action_id == action_id for r in case.recordings)
            assert sum(e.action.action_id == action_id for e in entries) == recorded

        # 6.9: the incident filter keeps exactly that incident's entries, in order.
        for incident_id in last_saved:
            filtered = storage.list_actions(incident_id=incident_id)
            assert filtered == [e for e in entries if e.action.incident_id == incident_id]
