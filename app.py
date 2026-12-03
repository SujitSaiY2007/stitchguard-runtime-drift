"""StitchGuard replay workbench: deterministic input, validation, and inspection."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from config import (
    APP_SUBTITLE,
    APP_TITLE,
    CORRELATION_WINDOW_SECONDS,
    REQUIRED_KIRO_FILES,
    SCENARIO_DESCRIPTIONS,
    SCENARIO_FILES,
)
from core.replay_engine import replay_jsonl

ROOT = Path(__file__).resolve().parent


def load_scenario(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Load normalized event records and human-readable replay issues."""
    result = replay_jsonl(path)
    records = [event.model_dump(mode="json") for event in result.events]
    errors = [issue.display() for issue in result.issues]
    return records, errors


def workspace_readiness() -> list[tuple[str, bool]]:
    """Return the tracked Kiro workspace files and their presence status."""
    return [(relative_path, (ROOT / relative_path).is_file()) for relative_path in REQUIRED_KIRO_FILES]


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


def render_page() -> None:
    """Render the offline replay workbench without importing unfinished engines."""
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon="🧵",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(
        """
        <style>
        .stApp { background: #0B0B0F; color: #FFFFFF; }
        .block-container { max-width: 1550px; padding-top: 1.4rem; }
        [data-testid="stMetric"] {
            background: #14141C; border: 2px solid #FFFFFF;
            padding: 0.85rem 1rem; box-shadow: 5px 5px 0 #00FF66;
        }
        [data-testid="stMetricLabel"] p { color: #B8B8C5; }
        [data-testid="stMetricValue"] { color: #FFFFFF; font-family: monospace; }
        div[data-testid="stDataFrame"] { border: 2px solid #3A3A46; }
        .sg-kicker {
            color: #00FF66; font-family: monospace; letter-spacing: .16em;
            font-size: .78rem; font-weight: 800;
        }
        .sg-subtitle { color: #B8B8C5; margin-top: -.6rem; }
        .sg-banner {
            border: 2px solid #00FF66; padding: 0.8rem 1rem;
            box-shadow: 5px 5px 0 #00FF66; background: #14141C;
            margin: .6rem 0 1.2rem 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        '<div class="sg-kicker">RUNTIME INTELLIGENCE / DETERMINISTIC REPLAY</div>',
        unsafe_allow_html=True,
    )
    st.title("🧵 STITCHGUARD")
    st.markdown(f'<div class="sg-subtitle">{APP_SUBTITLE}</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="sg-banner"><strong>LOCAL REPLAY</strong> · Synthetic JSONL fixtures · '
        '<strong>SIMULATION ONLY</strong> · No host-level actions are performed.</div>',
        unsafe_allow_html=True,
    )

    selected_scenario = st.selectbox("Select scenario", list(SCENARIO_FILES))
    replay = replay_jsonl(SCENARIO_FILES[selected_scenario])
    records = [event.model_dump(mode="json") for event in replay.events]
    errors = [issue.display() for issue in replay.issues]
    st.caption(SCENARIO_DESCRIPTIONS[selected_scenario])

    source_types = sorted({str(record["event_type"]) for record in records})
    columns = st.columns(4)
    columns[0].metric("VALID EVENTS", len(records))
    columns[1].metric("SOURCE TYPES", len(source_types))
    columns[2].metric("CORRELATION WINDOW", f"{CORRELATION_WINDOW_SECONDS}s")
    columns[3].metric("DATA-QUALITY ISSUES", len(errors))

    timeline_tab, records_tab, quality_tab = st.tabs(
        ["Replay timeline", "Event records", "Data quality"]
    )

    with timeline_tab:
        st.subheader("Cross-layer event stream")
        if records:
            frame = pd.DataFrame(
                [
                    {
                        "event_id": record["event_id"],
                        "event_type": record["event_type"],
                        "source": record["source"],
                        "timestamp": record["timestamp"],
                        "service_id": record["service_id"],
                        "process_id": record["process_id"],
                    }
                    for record in records
                ]
            )
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
            origin = frame["timestamp"].min()
            frame["elapsed_seconds"] = (frame["timestamp"] - origin).dt.total_seconds()
            figure = px.scatter(
                frame,
                x="elapsed_seconds",
                y="event_type",
                color="event_type",
                hover_name="event_id",
                hover_data=["timestamp", "source", "service_id", "process_id"],
                labels={
                    "elapsed_seconds": "Seconds since first observation",
                    "event_type": "Signal source",
                },
            )
            figure.update_layout(
                template="plotly_dark",
                paper_bgcolor="#14141C",
                plot_bgcolor="#14141C",
                margin={"l": 10, "r": 10, "t": 25, "b": 10},
                legend_title_text="Signal source",
            )
            st.plotly_chart(figure, use_container_width=True)
            st.caption(
                "This view plots observed events only. Drift scoring and cross-source "
                "incident correlation are deliberately not inferred in this pre-Kiro build."
            )
        else:
            st.warning("No valid events are available for this scenario.")

        with st.expander("Pipeline implementation status", expanded=True):
            status_rows = [
                {"Stage": "1 · Collect / deterministic replay", "Status": "READY"},
                {"Stage": "2 · Normalize / validate", "Status": "READY" if not errors else "DEGRADED"},
                {"Stage": "3 · Drift / sliding-window correlation", "Status": "PENDING KIRO PHASE"},
                {"Stage": "4 · Incident reconstruction / evidence UI", "Status": "PENDING KIRO PHASE"},
                {"Stage": "5 · Safe policy simulator / audit trail", "Status": "PENDING KIRO PHASE"},
            ]
            st.dataframe(pd.DataFrame(status_rows), use_container_width=True, hide_index=True)

    with records_tab:
        st.subheader("Normalized event records")
        if records:
            selected_sources = st.multiselect(
                "Filter by source type",
                options=source_types,
                default=source_types,
            )
            filtered_records = [
                record for record in records if record["event_type"] in selected_sources
            ]
            st.dataframe(
                _event_frame(filtered_records),
                use_container_width=True,
                hide_index=True,
            )
            st.download_button(
                "Export normalized replay (JSON)",
                data=json.dumps(records, indent=2, sort_keys=True),
                file_name=f"{selected_scenario.lower().replace(' ', '_')}_normalized.json",
                mime="application/json",
            )
        else:
            st.info("There are no valid records to display or export.")

    with quality_tab:
        st.subheader("Replay quality report")
        quality_columns = st.columns(3)
        quality_columns[0].metric("NON-EMPTY SOURCE ROWS", replay.records_seen)
        quality_columns[1].metric("ACCEPTED", len(records))
        quality_columns[2].metric("SKIPPED / FILE ERRORS", replay.skipped_records)
        if source_types:
            counts = (
                pd.Series([record["event_type"] for record in records])
                .value_counts()
                .rename_axis("Signal source")
                .to_frame("Events")
            )
            st.dataframe(counts, use_container_width=True)
        if errors:
            with st.expander("Validation and parsing details", expanded=True):
                for error in errors:
                    st.error(error)
        else:
            st.success("Every non-empty JSONL record passed parsing and event-contract validation.")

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
            use_container_width=True,
            hide_index=True,
        )

    st.markdown("---")
    st.caption(
        "StitchGuard pre-Kiro replay increment · Synthetic data only · "
        "Correlation is not proof of causation · Containment is simulation-only."
    )


if __name__ == "__main__":
    render_page()
