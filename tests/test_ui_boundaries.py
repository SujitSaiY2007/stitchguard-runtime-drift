"""Static boundary checks for the Autopsy UI, the pipeline and the timer-free layers.

Every check parses source text with ``ast`` and never imports the scanned code.

- The UI (``app.py`` and ``ui/``) obtains analysis only through ``run_scenario``:
  it imports neither ``core.baseline_detector`` nor ``core.sliding_window`` and
  never names ``correlate_events``, ``build_incidents``, ``recommend_actions``
  or ``detect_drift`` (the last closes the route of re-importing the detector
  through another module).
- ``core/pipeline.py`` imports no Streamlit, Plotly or storage module.
- ``core/``, ``adapters/`` and ``database/`` hold no timers, sleeps or background
  threads. ``threading`` is allowed only in ``database/storage.py`` and only as
  ``threading.Lock``.
- The UI source text contains no Forbidden_Wording.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from config import DEFAULT_SCENARIO, SCENARIO_FILES
from core.incident_builder import FORBIDDEN_WORDING

ROOT = Path(__file__).resolve().parents[1]
UI_FILES: tuple[Path, ...] = (ROOT / "app.py", *sorted((ROOT / "ui").glob("*.py")))
PIPELINE_FILE = ROOT / "core" / "pipeline.py"
STORAGE_FILE = ROOT / "database" / "storage.py"
TIMER_FREE_ROOTS: tuple[str, ...] = ("core", "adapters", "database")

FORBIDDEN_UI_MODULES: tuple[str, ...] = ("core.baseline_detector", "core.sliding_window")
FORBIDDEN_UI_NAMES: frozenset[str] = frozenset(
    {"correlate_events", "build_incidents", "recommend_actions", "detect_drift"}
)
FORBIDDEN_PIPELINE_ROOTS: frozenset[str] = frozenset({"streamlit", "plotly", "database"})
FORBIDDEN_TIMER_ROOTS: frozenset[str] = frozenset(
    {"time", "sched", "asyncio", "concurrent", "multiprocessing", "_thread"}
)


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _is_forbidden_ui_module(name: str) -> bool:
    return any(name == module or name.startswith(f"{module}.") for module in FORBIDDEN_UI_MODULES)


def _root(name: str) -> str:
    return name.split(".", 1)[0]


# --- Scanners -------------------------------------------------------------------


def ui_boundary_violations(tree: ast.AST) -> list[str]:
    """Return every detection, correlation or incident-construction reference in ``tree``."""
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                f"{node.lineno}: import {alias.name}"
                for alias in node.names
                if _is_forbidden_ui_module(alias.name)
            )
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if _is_forbidden_ui_module(module):
                found.append(f"{node.lineno}: from {module} import ...")
            found.extend(
                f"{node.lineno}: from {module} import {alias.name}"
                for alias in node.names
                if alias.name in FORBIDDEN_UI_NAMES
                or _is_forbidden_ui_module(f"{module}.{alias.name}")
            )
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_UI_NAMES:
            found.append(f"{node.lineno}: name {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_UI_NAMES:
            found.append(f"{node.lineno}: attribute .{node.attr}")
    return found


def imported_roots(tree: ast.AST) -> set[str]:
    """Return the top-level package of every absolute import in ``tree``, at any depth."""
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(_root(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            roots.add(_root(node.module))
    return roots


def timer_violations(tree: ast.AST, *, allow_threading_lock: bool) -> list[str]:
    """Return every timer, sleep or thread reference in ``tree``.

    With ``allow_threading_lock`` the module may ``import threading`` (no alias)
    or ``from threading import Lock``, and may use ``threading`` only as
    ``threading.Lock``.
    """
    found: list[str] = []
    lock_refs: set[int] = set()
    threading_names: list[ast.Name] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = _root(alias.name)
                if root in FORBIDDEN_TIMER_ROOTS:
                    found.append(f"{node.lineno}: import {alias.name}")
                elif root == "threading" and (
                    not allow_threading_lock or alias.name != "threading" or alias.asname
                ):
                    found.append(f"{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = _root(node.module or "")
            names = [alias.name for alias in node.names]
            if root in FORBIDDEN_TIMER_ROOTS:
                found.append(f"{node.lineno}: from {node.module} import {', '.join(names)}")
            elif root == "threading" and (
                not allow_threading_lock or node.module != "threading" or names != ["Lock"]
            ):
                found.append(f"{node.lineno}: from {node.module} import {', '.join(names)}")
        elif isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called == "sleep":
                found.append(f"{node.lineno}: call to sleep")
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "threading" and node.attr == "Lock" and allow_threading_lock:
                lock_refs.add(id(node.value))
        if isinstance(node, ast.Name) and node.id == "threading":
            threading_names.append(node)
    found.extend(
        f"{name.lineno}: threading used other than threading.Lock"
        for name in threading_names
        if id(name) not in lock_refs
    )
    return found


def forbidden_wording_lines(text: str) -> list[str]:
    """Return ``line: match`` for every Forbidden_Wording match in ``text``."""
    return [
        f"{text.count(chr(10), 0, match.start()) + 1}: {match.group(0)!r}"
        for match in FORBIDDEN_WORDING.finditer(text)
    ]


# --- Scanner self-checks ---------------------------------------------------------------


@pytest.mark.parametrize(
    "snippet",
    [
        "from core.correlation_engine import correlate_events",
        "from core.incident_builder import build_incidents as build",
        "from core.policy_engine import recommend_actions",
        "import core.baseline_detector as detector",
        "from core import sliding_window",
        "from core.sliding_window import SlidingWindow",
        "import core.pipeline\ncore.pipeline.detect_drift(None)",
        "def render():\n    from core.correlation_engine import correlate_events\n",
    ],
)
def test_ui_boundary_scanner_flags_forbidden_references(snippet: str) -> None:
    """Validates: Requirements 8.1, 13.7."""
    assert ui_boundary_violations(ast.parse(snippet))


def test_ui_boundary_scanner_accepts_the_allowed_routes() -> None:
    """Validates: Requirements 8.1, 13.7."""
    snippet = (
        "from core.pipeline import PipelineResult, run_scenario\n"
        "from core.policy_engine import approve_and_simulate, decide\n"
        "from database.storage import SQLiteStorage\n"
    )
    assert ui_boundary_violations(ast.parse(snippet)) == []


@pytest.mark.parametrize(
    ("snippet", "allow_lock"),
    [
        ("import time\ntime.sleep(1)", True),
        ("from time import sleep\nsleep(1)", True),
        ("import sched", True),
        ("import asyncio", True),
        ("from concurrent.futures import ThreadPoolExecutor", True),
        ("from threading import Timer", True),
        ("from threading import Lock", False),
        ("import threading\nthreading.Thread(target=print).start()", True),
        ("import threading as t\nlock = t.Lock()", True),
        ("import threading\nlock = threading.Lock()", False),
        ("def wait(clock):\n    clock.sleep(0.6)\n", True),
    ],
)
def test_timer_scanner_flags_timers_sleeps_and_threads(snippet: str, allow_lock: bool) -> None:
    """Validates: Requirements 8.9, 13.7."""
    assert timer_violations(ast.parse(snippet), allow_threading_lock=allow_lock)


@pytest.mark.parametrize(
    "snippet",
    ["import threading\nlock = threading.Lock()", "from threading import Lock\nlock = Lock()"],
)
def test_timer_scanner_allows_a_lock_where_permitted(snippet: str) -> None:
    """Validates: Requirements 8.9, 13.7."""
    assert timer_violations(ast.parse(snippet), allow_threading_lock=True) == []


def test_forbidden_wording_scan_reports_line_numbers_and_ignores_because() -> None:
    """Validates: Requirements 10.5."""
    text = 'ok = "because"\nbad = "Root\n Cause Confirmed"\n'
    assert forbidden_wording_lines(text) == ["2: 'Root\\n Cause'"]


# --- Repository checks ---------------------------------------------------------------


def test_ui_scan_covers_app_and_every_ui_module() -> None:
    """Validates: Requirements 8.1."""
    names = {_relative(path) for path in UI_FILES}
    assert {
        "app.py",
        "ui/dashboard.py",
        "ui/evidence_panel.py",
        "ui/incident_timeline.py",
        "ui/playbook_panel.py",
        "ui/replay_controls.py",
        "ui/theme.py",
    } <= names


@pytest.mark.parametrize("path", UI_FILES, ids=_relative)
def test_ui_does_not_import_detection_correlation_or_incident_construction(path: Path) -> None:
    """Validates: Requirements 8.1, 13.7."""
    assert ui_boundary_violations(_parse(path)) == [], _relative(path)


def test_pipeline_imports_no_streamlit_plotly_or_storage() -> None:
    """Validates: Requirements 7.13, 13.7."""
    roots = imported_roots(_parse(PIPELINE_FILE))
    assert "core" in roots
    assert roots.isdisjoint(FORBIDDEN_PIPELINE_ROOTS), roots & FORBIDDEN_PIPELINE_ROOTS


def _timer_free_files() -> list[Path]:
    return sorted(path for root in TIMER_FREE_ROOTS for path in (ROOT / root).rglob("*.py"))


def test_timer_scan_covers_core_adapters_and_database() -> None:
    """Validates: Requirements 8.9."""
    names = {_relative(path) for path in _timer_free_files()}
    assert {"core/pipeline.py", "core/policy_engine.py", "database/storage.py"} <= names
    assert any(name.startswith("adapters/") for name in names)


@pytest.mark.parametrize("path", _timer_free_files(), ids=_relative)
def test_core_adapters_and_database_have_no_timers_sleeps_or_threads(path: Path) -> None:
    """Validates: Requirements 8.9, 13.7."""
    violations = timer_violations(_parse(path), allow_threading_lock=path == STORAGE_FILE)
    assert violations == [], _relative(path)


def test_architecture_steering_allows_timers_only_in_the_ui_layer() -> None:
    """Validates: Requirements 8.9."""
    text = (ROOT / ".kiro" / "steering" / "architecture.md").read_text(encoding="utf-8")
    assert "No background threads or timers in `core/`, `adapters/` or `database/`." in text
    assert "A UI-layer timer" in text
    assert "only to trigger the same deterministic step function a user can press" in text


@pytest.mark.parametrize("path", UI_FILES, ids=_relative)
def test_ui_source_contains_no_forbidden_wording(path: Path) -> None:
    """Validates: Requirements 10.5, 13.7."""
    text = path.read_text(encoding="utf-8")
    assert forbidden_wording_lines(text) == [], _relative(path)


def test_default_scenario_is_a_configured_scenario() -> None:
    """Validates: Requirements 8.15."""
    assert DEFAULT_SCENARIO == "Cascading Failure"
    assert DEFAULT_SCENARIO in SCENARIO_FILES
