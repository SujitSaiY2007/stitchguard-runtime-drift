"""Bootable Streamlit shell for inspecting deterministic StitchGuard scenarios."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from config import (
    APP_SUBTITLE,
    APP_TITLE,
    CORRELATION_WINDOW_SECONDS,
    REQUIRED_KIRO_FILES,
    SCENARIO_DESCRIPTIONS,
    SCENARIO_FILES,
)
from core.event_schema import NormalizedEvent

ROOT = Path(__file__).resolve().parent


def load_scenario(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Load raw JSONL rows and validate them without invoking unfinished engines."""
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return [], [f"Unable to read {path.name}: {exc}"]

    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            raw_record = json.loads(line)
            if not isinstance(raw_record, dict):
                raise ValueError("JSONL record must be an object")
            NormalizedEvent.model_validate(raw_record)
            records.append(raw_record)
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            errors.append(f"Line {line_number}: {exc}")
    return records, errors


def workspace_readiness() -> list[tuple[str, bool]]:
    """Return the tracked Kiro workspace files and their presence status."""
    return [(relative_path, (ROOT / relative_path).is_file()) for relative_path in REQUIRED_KIRO_FILES]


def render_page() -> None:
    """Render the deployable foundation UI using only completed modules."""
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
        .block-container { max-width: 1500px; padding-top: 1.4rem; }
        [data-testid="stMetric"] {
            background: #14141C;
            border: 2px solid #FFFFFF;
            padding: 0.9rem 1rem;
            box-shadow: 5px 5px 0 #00FF66;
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
        .sg-mono { font-family: monospace; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown('<div class="sg-kicker">RUNTIME INTELLIGENCE / FOUNDATION BUILD</div>', unsafe_allow_html=True)
    st.title("🧵 STITCHGUARD")
    st.markdown(f'<div class="sg-subtitle">{APP_SUBTITLE}</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="sg-banner"><strong>REPLAY MODE</strong> · Deterministic local fixtures · '
        '<strong>SIMULATION ONLY</strong> · No host-level actions are performed.</div>',
        unsafe_allow_html=True,
    )

    selected_scenario = st.selectbox("Select deterministic scenario", list(SCENARIO_FILES))
    scenario_path = SCENARIO_FILES[selected_scenario]
    records, errors = load_scenario(scenario_path)
    description = SCENARIO_DESCRIPTIONS[selected_scenario]

    st.caption(description)
    source_count = len({str(record.get("event_type", "")) for record in records})
    valid_count = len(records)
    col_events, col_sources, col_window, col_validation = st.columns(4)
    col_events.metric("EVENTS LOADED", valid_count)
    col_sources.metric("SOURCE TYPES", source_count)
    col_window.metric("CORRELATION WINDOW", f"{CORRELATION_WINDOW_SECONDS}s")
    col_validation.metric("CONTRACT ERRORS", len(errors))

    left, right = st.columns([1.55, 1])
    with left:
        st.subheader("Event stream / raw replay")
        if records:
            table_rows = [
                {
                    "UTC timestamp": record["timestamp"],
                    "Event ID": record["event_id"],
                    "Source": record["event_type"],
                    "Host": record["host_id"],
                    "Service": record["service_id"],
                    "Process": record["process_id"],
                    "Metrics": json.dumps(record.get("metrics", {}), sort_keys=True),
                }
                for record in records
            ]
            st.dataframe(
                pd.DataFrame(table_rows),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.warning("No valid events were loaded for this scenario.")

    with right:
        st.subheader("Pipeline readiness")
        status_rows = [
            {"Stage": "1 · Collect / replay", "Status": "READY"},
            {"Stage": "2 · Normalize / validate", "Status": "READY" if not errors else "DEGRADED"},
            {"Stage": "3 · Drift / correlate", "Status": "SPEC-DRIVEN IMPLEMENTATION PENDING"},
            {"Stage": "4 · Incident reconstruction", "Status": "SPEC-DRIVEN IMPLEMENTATION PENDING"},
            {"Stage": "5 · Safe policy simulation", "Status": "SPEC-DRIVEN IMPLEMENTATION PENDING"},
        ]
        st.dataframe(pd.DataFrame(status_rows), use_container_width=True, hide_index=True)
        st.info(
            "This foundation release intentionally does not import unfinished engine modules. "
            "Implement each stage against its Kiro specification."
        )

    if errors:
        with st.expander("Data validation details", expanded=True):
            for error in errors:
                st.error(error)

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
        "StitchGuard foundation · Synthetic data only · Correlation is not proof of causation · "
        "Containment actions are simulated."
    )


if __name__ == "__main__":
    render_page()
