"""Neobrutalist theme tokens and scoped CSS for the Autopsy command center.

Every selector in ``CSS`` targets an ``sg-`` class name, or a Streamlit element
whose ``key`` starts with ``sg_`` (Streamlit adds the class ``st-key-<key>`` to
keyed containers and widgets). Nothing restyles Streamlit controls globally, so
controls outside StitchGuard panels keep their default behaviour.

Usage from other UI modules:

- ``inject_css()`` once per full run, before any ``sg-`` markup.
- ``badge_html(label, level)`` for severity and alert badges with text, so
  colour is never the only signal.
- ``st.container(key="sg_panel_<name>")`` for a bordered panel with a hard
  offset shadow, and ``st.container(key="sg_kpis")`` around ``st.metric`` cards.
"""

from __future__ import annotations

import html
from collections.abc import Mapping
from enum import Enum
from types import MappingProxyType

import streamlit as st

__all__ = [
    "BACKGROUND",
    "BORDER",
    "CSS",
    "MUTED_TEXT",
    "SEVERITY_COLOURS",
    "SURFACE",
    "TEXT",
    "badge_html",
    "inject_css",
]

BACKGROUND = "#0B0B0F"
SURFACE = "#14141C"
TEXT = "#FFFFFF"
MUTED_TEXT = "#B8B8C5"
BORDER = "#3A3A46"
MONO_FONT = 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'
SANS_FONT = '"Inter", "Segoe UI", Helvetica, Arial, sans-serif'

SEVERITY_COLOURS: Mapping[str, str] = MappingProxyType(
    {
        "info": "#8FA3B8",  # cool neutral
        "warning": "#FFB020",  # amber
        "high": "#FF6B35",  # orange
        "critical": "#FF3B4F",  # red
        "healthy": "#00FF66",  # green
    }
)
"""Severity tokens from ``ui-design.md``, keyed by lower-case level name."""

_LEVEL_ALIASES: Mapping[str, str] = MappingProxyType({"none": "healthy", "ok": "healthy"})
"""Alert level ``"none"`` (from ``ReplayFrame.alert_level``) renders as healthy."""

_BADGE_RULES = "\n".join(
    f".sg-badge-{level} {{ background: {colour}; }}" for level, colour in SEVERITY_COLOURS.items()
)
_STREAM_RULES = "\n".join(
    f".sg-stream-row-{level} {{ border-left-color: {colour}; }}"
    for level, colour in SEVERITY_COLOURS.items()
)

CSS = f"""
/* StitchGuard scoped styles: sg- classes and sg_-keyed Streamlit elements only. */
.sg-mono, .sg-mono * {{ font-family: {MONO_FONT}; }}
.sg-muted {{ color: {MUTED_TEXT}; }}
.sg-kicker {{
    color: {SEVERITY_COLOURS["healthy"]}; font-family: {MONO_FONT};
    letter-spacing: .16em; font-size: .78rem; font-weight: 800;
}}
.sg-subtitle {{ color: {MUTED_TEXT}; }}

.sg-header {{
    display: flex; flex-wrap: wrap; align-items: center; gap: .6rem 1rem;
    background: {SURFACE}; border: 2px solid {TEXT};
    box-shadow: 5px 5px 0 {SEVERITY_COLOURS["healthy"]};
    padding: .7rem 1rem; margin: 0 0 1rem 0;
}}
.sg-title {{
    font-family: {SANS_FONT}; font-weight: 900; font-size: 1.35rem;
    letter-spacing: .1em; color: {TEXT};
}}
.sg-mode {{
    font-family: {MONO_FONT}; font-weight: 800; font-size: .75rem; letter-spacing: .1em;
    color: {BACKGROUND}; background: {TEXT}; border: 2px solid {TEXT}; padding: .05rem .45rem;
}}
.sg-source-status {{ font-family: {MONO_FONT}; font-size: .8rem; color: {TEXT}; }}
.sg-source-active {{ color: {SEVERITY_COLOURS["healthy"]}; }}
.sg-source-nodata {{ color: {SEVERITY_COLOURS["info"]}; }}
.sg-source-degraded {{ color: {SEVERITY_COLOURS["warning"]}; }}

.sg-banner {{
    border: 2px solid {SEVERITY_COLOURS["healthy"]}; padding: .8rem 1rem;
    box-shadow: 5px 5px 0 {SEVERITY_COLOURS["healthy"]}; background: {SURFACE};
    margin: .6rem 0 1.2rem 0;
}}
.sg-sim-only {{
    display: inline-block; font-family: {MONO_FONT}; font-weight: 800; font-size: .72rem;
    letter-spacing: .1em; color: {SEVERITY_COLOURS["warning"]}; background: {BACKGROUND};
    border: 2px solid {SEVERITY_COLOURS["warning"]}; padding: .05rem .45rem;
}}

.sg-panel {{
    background: {SURFACE}; border: 2px solid {TEXT}; box-shadow: 5px 5px 0 {BORDER};
    padding: .8rem 1rem; margin: 0 0 1rem 0;
}}
.sg-panel-title {{
    font-family: {SANS_FONT}; font-weight: 800; font-size: .9rem; letter-spacing: .08em;
    text-transform: uppercase; color: {TEXT}; margin: 0 0 .5rem 0;
}}

.sg-badge {{
    display: inline-block; font-family: {MONO_FONT}; font-weight: 800; font-size: .74rem;
    letter-spacing: .06em; color: {BACKGROUND}; border: 2px solid {BACKGROUND};
    box-shadow: 2px 2px 0 {TEXT}; padding: .05rem .45rem; margin-right: .35rem;
}}
{_BADGE_RULES}

.sg-chip {{
    display: inline-block; font-family: {MONO_FONT}; font-size: .8rem; color: {TEXT};
    background: {BACKGROUND}; border: 2px solid {BORDER}; padding: .05rem .4rem;
    margin: 0 .3rem .3rem 0;
}}
.sg-tag {{
    display: inline-block; font-family: {MONO_FONT}; font-weight: 800; font-size: .7rem;
    text-transform: uppercase; letter-spacing: .06em; color: {TEXT};
    border: 2px solid {TEXT}; padding: 0 .3rem; margin-right: .35rem;
}}

.sg-note {{
    background: {SURFACE}; border: 2px solid {SEVERITY_COLOURS["warning"]};
    box-shadow: 4px 4px 0 {SEVERITY_COLOURS["warning"]}; color: {TEXT};
    font-weight: 700; padding: .6rem .8rem; margin: .8rem 0;
}}
.sg-card {{
    background: {SURFACE}; border: 2px solid {TEXT}; box-shadow: 5px 5px 0 {TEXT};
    padding: .8rem 1rem; margin: 0 0 1rem 0;
}}
.sg-card-title {{
    font-family: {SANS_FONT}; font-weight: 900; letter-spacing: .08em; margin: 0 0 .4rem 0;
}}
.sg-card-amber {{
    border-color: {SEVERITY_COLOURS["warning"]};
    box-shadow: 5px 5px 0 {SEVERITY_COLOURS["warning"]};
}}
.sg-card-amber .sg-card-title {{ color: {SEVERITY_COLOURS["warning"]}; }}
.sg-card-green {{
    border-color: {SEVERITY_COLOURS["healthy"]};
    box-shadow: 5px 5px 0 {SEVERITY_COLOURS["healthy"]};
}}
.sg-card-green .sg-card-title {{ color: {SEVERITY_COLOURS["healthy"]}; }}
.sg-card-red {{
    border-color: {SEVERITY_COLOURS["critical"]};
    box-shadow: 5px 5px 0 {SEVERITY_COLOURS["critical"]};
}}
.sg-card-red .sg-card-title {{ color: {SEVERITY_COLOURS["critical"]}; }}

.sg-stream-row {{
    border-left: 4px solid {BORDER}; border-bottom: 1px solid {BORDER};
    padding: .35rem .5rem; margin: 0 0 .25rem 0; font-size: .8rem; line-height: 1.35;
}}
{_STREAM_RULES}

.sg-replay-position {{ font-family: {MONO_FONT}; font-size: .85rem; color: {TEXT}; }}

.sg-focusable:focus-visible {{
    outline: 2px solid {SEVERITY_COLOURS["healthy"]}; outline-offset: 2px;
}}

/* Keyed Streamlit containers: st.container(key="sg_panel_...") and key="sg_kpis". */
[class*="st-key-sg_panel"] {{
    background: {SURFACE}; border: 2px solid {TEXT}; border-radius: 0;
    box-shadow: 5px 5px 0 {BORDER}; padding: .8rem 1rem;
}}
[class*="st-key-sg_"] [data-testid="stMetric"] {{
    background: {SURFACE}; border: 2px solid {TEXT}; border-radius: 0;
    padding: .85rem 1rem; box-shadow: 5px 5px 0 {SEVERITY_COLOURS["healthy"]};
}}
[class*="st-key-sg_"] [data-testid="stMetricLabel"] p {{ color: {MUTED_TEXT}; }}
[class*="st-key-sg_"] [data-testid="stMetricValue"] {{ font-family: {MONO_FONT}; }}

/* Replay control buttons (keys sg_step, sg_reveal_all, sg_reset). */
[class*="st-key-sg_replay"] button {{
    border: 2px solid {TEXT}; border-radius: 0; font-family: {MONO_FONT}; font-weight: 800;
    box-shadow: 3px 3px 0 {SEVERITY_COLOURS["healthy"]};
}}
[class*="st-key-sg_replay"] button:disabled {{ box-shadow: none; opacity: .45; }}
[class*="st-key-sg_"] button:focus-visible,
[class*="st-key-sg_"] input:focus-visible,
[class*="st-key-sg_"] [role="switch"]:focus-visible {{
    outline: 2px solid {SEVERITY_COLOURS["healthy"]}; outline-offset: 2px;
}}
"""
"""The full scoped stylesheet. Built once from the tokens above; never mutated."""


def inject_css() -> None:
    """Add the scoped StitchGuard stylesheet to the page. Call once per full run."""
    st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)


def _normalise_level(level: str | Enum) -> str:
    raw = level.value if isinstance(level, Enum) else level
    key = str(raw).strip().lower()
    key = _LEVEL_ALIASES.get(key, key)
    if key not in SEVERITY_COLOURS:
        valid = ", ".join([*SEVERITY_COLOURS, *_LEVEL_ALIASES])
        raise ValueError(f"unknown badge level {raw!r}; valid: {valid}")
    return key


def badge_html(label: str, level: str | Enum) -> str:
    """Return a text badge coloured by ``level``.

    ``label`` is HTML-escaped, so identifiers and user text cannot inject markup.
    ``level`` is a severity name (``info``, ``warning``, ``high``, ``critical``,
    ``healthy``), a ``Severity`` value, or the alert level ``none`` (healthy).

    Raises:
        ValueError: ``level`` is not a known level name.
    """
    key = _normalise_level(level)
    return f'<span class="sg-badge sg-badge-{key}">{html.escape(str(label))}</span>'
