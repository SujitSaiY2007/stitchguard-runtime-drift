"""StitchGuard Autopsy command center: Streamlit bootstrap and composition only.

Analysis comes from one call, ``core.pipeline.run_scenario``, cached per
scenario path, and its Replay_Frames are cached per scenario path and cursor.
The UI modules render the resulting domain values; the playbook
panel calls the policy engine's decision functions and the audit storage.
Nothing here runs detection, correlation or incident construction.

Run order on every full run: count the run for the Auto-play ticker, configure
the page, inject the scoped CSS, render the header (which loads the selected
scenario), sync replay and playbook session state, render the replay controls
(which return the Replay_Frame on screen), then the KPI row and the tabs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from config import (
    APP_SUBTITLE,
    APP_TITLE,
    DEFAULT_SCENARIO,
    IN_MEMORY_DB,
    REQUIRED_KIRO_FILES,
    SCENARIO_DESCRIPTIONS,
    SCENARIO_FILES,
    resolve_db_path,
)
from core.event_schema import NormalizedEvent
from core.pipeline import PipelineResult, ReplayFrame, run_scenario
from database.storage import SQLiteStorage, StorageError
from ui.dashboard import render_data_state, render_event_stream, render_header, render_kpis
from ui.evidence_panel import render_evidence_panel
from ui.incident_timeline import render_autopsy_timeline
from ui.playbook_panel import render_playbook, utc_now
from ui.replay_controls import ensure_state, format_utc, mark_full_run, render_replay_controls
from ui.theme import inject_css

ROOT = Path(__file__).resolve().parent
AUTOPSY_COLUMNS: tuple[float, ...] = (1, 2, 1.3)
"""Width ratios of the event stream, Autopsy timeline and evidence panel."""


def load_scenario(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Load normalized event records and human-readable replay issues."""
    result = run_scenario(path)
    records = [event.model_dump(mode="json") for event in result.events]
    errors = [issue.display() for issue in result.issues]
    return records, errors


def workspace_readiness() -> list[tuple[str, bool]]:
    """Return the tracked Kiro workspace files and their presence status."""
    return [(relative_path, (ROOT / relative_path).is_file()) for relative_path in REQUIRED_KIRO_FILES]


# --------------------------------------------------------------------------- cached services


@st.cache_data(show_spinner=False)
def _cached_analysis(path: str) -> PipelineResult:
    """Run the pipeline once per scenario path.

    ``st.cache_data`` pickles the return value and hands each caller a fresh
    copy. ``PipelineResult`` is a frozen dataclass of frozen Pydantic models and
    tuples, so it pickles and unpickles to an equal value; the UI compares by
    value and ID, never by object identity.
    """
    return run_scenario(Path(path))


@st.cache_data(show_spinner=False)
def _cached_frame(path: str, cursor: int) -> ReplayFrame:
    """Return the Replay_Frame of the scenario at ``path`` for ``cursor``, once per pair.

    Keyed like ``_cached_analysis`` (the scenario path string) plus the cursor,
    so Auto-play computes each Prefix_Result once per process. ``ReplayFrame``
    is frozen and pickles to an equal value, as ``st.cache_data`` requires.
    """
    return _cached_analysis(path).frame(cursor)


@st.cache_resource(show_spinner=False)
def _cached_storage(location: str) -> SQLiteStorage:
    """Open and initialize one audit store per database location.

    The instance is shared across sessions and Streamlit script threads; it
    guards its single connection with a lock. A failed ``initialize`` raises,
    so nothing is cached and the next run tries again.
    """
    storage = SQLiteStorage(IN_MEMORY_DB if location == IN_MEMORY_DB else Path(location))
    storage.initialize()
    return storage


def _scenario_path(scenario: str) -> str:
    """Return the cache key of ``scenario``: its fixture path as a string."""
    return str(SCENARIO_FILES[scenario])


def _load(scenario: str) -> PipelineResult:
    return _cached_analysis(_scenario_path(scenario))


def _open_storage() -> tuple[SQLiteStorage | None, str | None]:
    """Return the audit store for ``resolve_db_path()``, or ``None`` and the error text."""
    location = resolve_db_path()
    try:
        return _cached_storage(str(location)), None
    except StorageError as exc:
        return None, f"Audit storage at {location} is unavailable: {exc}"


# --------------------------------------------------------------------------- tab content


def _event_frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Build a display-only frame from normalized events."""
    rows = [
        {
            "UTC timestamp": record["timestamp"],
            "Event ID": record["event_id"],
            "Source": record["event_type"],
            "Collector": record["source"],
            "Host": record["host_id"],
            "Service": record["service_id"],
            "Process": record["process_id"],
            "Metrics": json.dumps(record.get("metrics", {}), sort_keys=True),
        }
        for record in records
    ]
    return pd.DataFrame(rows)


def _late_event_rows(result: PipelineResult) -> list[dict[str, str]]:
    lookup: dict[str, NormalizedEvent] = {}
    for event in result.events:
        lookup.setdefault(event.event_id, event)
    rows: list[dict[str, str]] = []
    for event_id in result.report.late_events:
        event = lookup.get(event_id)
        rows.append(
            {
                "Event ID": event_id,
                "Source": event.event_type.value if event else "-",
                "UTC timestamp": format_utc(event.timestamp) if event else "-",
                "Service": event.service_id if event else "-",
            }
        )
    return rows


def _conflict_rows(result: PipelineResult) -> list[dict[str, object]]:
    return [
        {
            "Event ID": conflict.event_id,
            "Differing fields": ", ".join(conflict.differing_fields),
            "Rejected position": conflict.rejected_position,
        }
        for conflict in result.report.conflicts
    ]


def _invalid_event_rows(result: PipelineResult) -> list[dict[str, str]]:
    return [
        {"Event ID": entry.event_id, "Reason": entry.reason}
        for entry in result.report.invalid_events
    ]


def _render_table(title: str, rows: list[dict[str, Any]], empty: str) -> None:
    st.markdown(f"**{title}**")
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.caption(empty)


def _render_playbook_unavailable(message: str | None) -> None:
    with st.container(key="sg_panel_playbook"):
        st.markdown(
            '<div class="sg-panel-title">Playbook <span class="sg-sim-only">SIMULATION ONLY'
            "</span></div>",
            unsafe_allow_html=True,
        )
        st.error(message or "Audit storage is unavailable.")
        st.caption("Approval and rehearsal stay disabled until the audit store can be opened.")


def _render_autopsy(result: PipelineResult, frame: ReplayFrame) -> None:
    stream_col, timeline_col, evidence_col = st.columns(AUTOPSY_COLUMNS)
    with stream_col:
        render_event_stream(frame)
    with timeline_col:
        render_autopsy_timeline(frame)
    with evidence_col:
        record = render_evidence_panel(frame)

    storage, error = _open_storage()
    if storage is None:
        _render_playbook_unavailable(error)
        return
    render_playbook(result, record, storage, clock=utc_now, frame=frame)


def _render_event_records(result: PipelineResult, scenario: str) -> None:
    st.subheader("Normalized event records")
    records = [event.model_dump(mode="json") for event in result.events]
    if not records:
        st.info("There are no valid records to display or export.")
        return
    source_types = sorted({str(record["event_type"]) for record in records})
    selected_sources = st.multiselect(
        "Filter by source type",
        options=source_types,
        default=source_types,
    )
    filtered_records = [record for record in records if record["event_type"] in selected_sources]
    st.dataframe(_event_frame(filtered_records), hide_index=True)
    st.download_button(
        "Export normalized replay (JSON)",
        data=json.dumps(records, indent=2, sort_keys=True),
        file_name=f"{scenario.lower().replace(' ', '_')}_normalized.json",
        mime="application/json",
    )


def _render_data_quality(result: PipelineResult) -> None:
    st.subheader("Replay quality report")
    with st.container(key="sg_quality_kpis"):
        quality_columns = st.columns(3)
        quality_columns[0].metric("NON-EMPTY SOURCE ROWS", result.records_seen)
        quality_columns[1].metric("ACCEPTED", len(result.events))
        quality_columns[2].metric("SKIPPED / FILE ERRORS", len(result.issues))
    if result.events:
        counts = (
            pd.Series([event.event_type.value for event in result.events])
            .value_counts()
            .rename_axis("Signal source")
            .to_frame("Events")
        )
        st.dataframe(counts)
    if result.issues:
        with st.expander("Validation and parsing details", expanded=True):
            for issue in result.issues:
                st.error(issue.display())
    else:
        st.success("Every non-empty JSONL record passed parsing and event-contract validation.")

    st.subheader("Correlation input quality")
    _render_table(
        "Late events",
        _late_event_rows(result),
        "No late events: every event arrived inside the correlation window.",
    )
    _render_table(
        "Conflicts",
        _conflict_rows(result),
        "No conflicts: no event ID was repeated with a different payload.",
    )
    _render_table(
        "Invalid events",
        _invalid_event_rows(result),
        "No invalid events: every metric value was numeric.",
    )


def _render_readiness() -> None:
    with st.expander("Kiro workspace readiness", expanded=False):
        readiness = workspace_readiness()
        ready_count = sum(is_ready for _, is_ready in readiness)
        st.progress(ready_count / len(readiness) if readiness else 0.0)
        st.caption(f"{ready_count} of {len(readiness)} required Kiro artifacts found.")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Artifact": path, "Status": "PRESENT" if present else "MISSING"}
                    for path, present in readiness
                ]
            ),
            hide_index=True,
        )


def _render_footer() -> None:
    st.markdown("---")
    st.caption(
        "StitchGuard Autopsy · Synthetic replay data only · "
        "Correlation is not proof of causation · Containment is simulation-only."
    )


# --------------------------------------------------------------------------- page


def render_page() -> None:
    """Render the Autopsy command center."""
    mark_full_run()
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon="🧵",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    inject_css()

    try:
        scenario, result = render_header(
            list(SCENARIO_FILES),
            _load,
            descriptions=SCENARIO_DESCRIPTIONS,
            subtitle=APP_SUBTITLE,
            default=DEFAULT_SCENARIO,
        )
    except ValueError as exc:
        st.error(f"The selected scenario could not be analysed: {exc}")
        _render_footer()
        return

    ensure_state(scenario, result)
    render_data_state(result)
    path = _scenario_path(scenario)
    # One Replay_Frame per run: the KPI row, event stream, timeline, evidence
    # panel and playbook all render this same Prefix_Result.
    frame = render_replay_controls(result, lambda cursor: _cached_frame(path, cursor))
    render_kpis(frame)

    autopsy_tab, records_tab, quality_tab = st.tabs(["Autopsy", "Event records", "Data quality"])
    with autopsy_tab:
        _render_autopsy(result, frame)
    with records_tab:
        _render_event_records(result, scenario)
    with quality_tab:
        _render_data_quality(result)

    _render_readiness()
    _render_footer()


if __name__ == "__main__":
    render_page()
