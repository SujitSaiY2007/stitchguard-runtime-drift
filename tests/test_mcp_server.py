"""Tests for the droppable, read-only StitchGuard MCP server.

``FastMCP.tool()`` returns the decorated function unchanged, so most tests call
the tools directly on the committed fixtures. Registration is checked through
``mcp.list_tools()`` and ``mcp.call_tool()``. No test starts the stdio loop:
``runpy.run_path`` uses a ``run_name`` other than ``"__main__"``.
"""

from __future__ import annotations

import ast
import asyncio
import json
import runpy
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.types import Tool

from config import SCENARIO_DESCRIPTIONS, SCENARIO_FILES
from core.incident_builder import contains_forbidden_wording
from core.pipeline import export_incident, run_scenario
from mcp_server import stitchguard_mcp as server

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "mcp_server" / "stitchguard_mcp.py"
MCP_CONFIG = ROOT / ".kiro" / "settings" / "mcp.json"
THIS_FILE = Path(__file__).resolve()

TOOL_NAMES = ("analyze_scenario", "explain_link", "get_incident", "list_scenarios")
STEMS = ("normal_runtime", "cascading_failure", "isolated_anomaly")
CASCADE_INCIDENT_ID = "INC-cascade-proc-01-20261201T100000Z"
ISOLATED_FINDING_ID = "FND-isolated-net-03-20261201T100028Z"
ISOLATED_SIGNAL_TEXT = (
    "Isolated signal: 1 source (network-collector), no corroborating process or heartbeat "
    "evidence. Not escalated."
)
SHARED_KEYS = {
    "host_id": "stitchguard-host-01",
    "process_entity": "pid-2048",
    "service_id": "checkout-worker",
}


def _tools(mcp: FastMCP) -> list[Tool]:
    return asyncio.run(mcp.list_tools())


def _assert_json_safe_and_carefully_worded(output: object) -> None:
    text = json.dumps(output, sort_keys=True)
    assert json.loads(text) == output
    assert not contains_forbidden_wording(text), text


# --- Registration -----------------------------------------------------------------------


def test_server_is_named_stitchguard_and_registers_exactly_four_read_only_tools() -> None:
    """Validates: Requirements 12.1, 12.3, 12.11."""
    tools = _tools(server.mcp)
    assert server.mcp.name == "stitchguard"
    assert sorted(tool.name for tool in tools) == list(TOOL_NAMES)
    for tool in tools:
        assert tool.annotations is not None, tool.name
        assert tool.annotations.readOnlyHint is True, tool.name
        assert tool.annotations.destructiveHint is False, tool.name


def test_tool_descriptions_and_instructions_contain_no_forbidden_wording() -> None:
    """Validates: Requirements 10.5, 12.3."""
    descriptions = [tool.description or "" for tool in _tools(server.mcp)]
    texts = [server.mcp.instructions or "", *descriptions]
    assert all(texts)
    for text in texts:
        assert not contains_forbidden_wording(text), text


def test_call_tool_returns_the_same_structured_data_as_a_direct_call() -> None:
    """Validates: Requirements 12.3."""
    _, listed = asyncio.run(server.mcp.call_tool("list_scenarios", {}))
    assert listed == {"result": server.list_scenarios()}
    _, analysed = asyncio.run(
        server.mcp.call_tool("analyze_scenario", {"scenario": "isolated_anomaly"})
    )
    assert analysed == server.analyze_scenario("isolated_anomaly")


# --- list_scenarios and analyze_scenario ------------------------------------------------------


def test_list_scenarios_returns_name_stem_and_description() -> None:
    """Validates: Requirements 12.5."""
    scenarios = server.list_scenarios()
    assert [entry["stem"] for entry in scenarios] == list(STEMS)
    assert scenarios == [
        {"name": name, "stem": path.stem, "description": SCENARIO_DESCRIPTIONS[name]}
        for name, path in SCENARIO_FILES.items()
    ]
    _assert_json_safe_and_carefully_worded(scenarios)


@pytest.mark.parametrize(
    ("stem", "counts"),
    [
        ("normal_runtime", (15, 0, 0, 0, 0, 0)),
        ("cascading_failure", (20, 40, 0, 1, 0, 3)),
        ("isolated_anomaly", (15, 2, 0, 0, 1, 0)),
    ],
)
def test_analyze_scenario_counts_match_the_pipeline(
    stem: str, counts: tuple[int, int, int, int, int, int]
) -> None:
    """Validates: Requirements 12.6."""
    output = server.analyze_scenario(stem)
    keys = ("events", "alerts", "issues", "incidents", "findings", "recommendations")
    assert output["stem"] == stem
    assert output["counts"] == dict(zip(keys, counts, strict=True))
    assert len(output["incidents"]) == output["counts"]["incidents"]
    assert len(output["findings"]) == output["counts"]["findings"]
    _assert_json_safe_and_carefully_worded(output)


def test_analyze_cascade_summarises_the_incident_as_correlated_not_proven() -> None:
    """Validates: Requirements 12.6."""
    output = server.analyze_scenario("cascading_failure")
    assert output["scenario"] == "Cascading Failure"
    assert output["findings"] == []
    (incident,) = output["incidents"]
    assert incident["incident_id"] == CASCADE_INCIDENT_ID
    assert incident["severity"] == "critical"
    assert incident["causal_status"] == "unproven"
    assert incident["note"] == "correlated, not proven"
    assert incident["service_id"] == "checkout-worker"
    assert incident["event_types"] == ["process", "network", "heartbeat"]
    assert incident["evidence_count"] == 20
    assert incident["recommended_actions"] == [
        "preserve_evidence",
        "pause_ingestion",
        "isolate_service",
    ]
    assert incident["simulation_only"] is True
    assert incident["explanation"].startswith("Probable sequence (correlated, not proven): ")


def test_analyze_isolated_summarises_the_finding_without_correlated_wording() -> None:
    """Validates: Requirements 2.5, 12.6."""
    output = server.analyze_scenario("isolated_anomaly")
    assert output["incidents"] == []
    (finding,) = output["findings"]
    assert finding["finding_id"] == ISOLATED_FINDING_ID
    assert finding["label"] == "isolated signal, not escalated"
    assert finding["severity"] == "warning"
    assert finding["event_ids"] == ["isolated-net-03"]
    assert finding["explanation"] == ISOLATED_SIGNAL_TEXT
    assert "correlated" not in json.dumps(finding).lower()


@pytest.mark.parametrize(
    "spelling", ["Cascading Failure", "cascading failure", "  CASCADING_failure  "]
)
def test_scenario_resolves_by_name_or_stem_case_insensitively(spelling: str) -> None:
    """Validates: Requirements 12.4."""
    assert server.analyze_scenario(spelling) == server.analyze_scenario("cascading_failure")


# --- get_incident ----------------------------------------------------------------------------


def test_get_incident_returns_the_pipeline_export() -> None:
    """Validates: Requirements 12.7."""
    output = server.get_incident("cascading_failure", CASCADE_INCIDENT_ID)
    pipeline = run_scenario(SCENARIO_FILES["Cascading Failure"])
    assert output == json.loads(export_incident(pipeline, CASCADE_INCIDENT_ID))
    assert output["note"] == "correlated, not proven"
    assert output["simulation_only"] is True
    assert output["audit_history"] == []
    assert output["incident"]["incident_id"] == CASCADE_INCIDENT_ID
    assert [event["event_id"] for event in output["evidence_events"]] == output["incident"][
        "evidence_event_ids"
    ]
    assert [action["status"] for action in output["recommendations"]] == ["proposed"] * 3
    _assert_json_safe_and_carefully_worded(output)


@pytest.mark.parametrize(
    ("stem", "incident_id", "valid"),
    [
        ("cascading_failure", "INC-missing", CASCADE_INCIDENT_ID),
        ("normal_runtime", CASCADE_INCIDENT_ID, "none"),
        ("isolated_anomaly", ISOLATED_FINDING_ID, "none"),
    ],
)
def test_get_incident_rejects_an_unknown_incident_id(
    stem: str, incident_id: str, valid: str
) -> None:
    """Validates: Requirements 12.7."""
    with pytest.raises(ValueError, match=rf"unknown incident '{incident_id}'.*valid: {valid}"):
        server.get_incident(stem, incident_id)


# --- explain_link ----------------------------------------------------------------------------


def test_explain_link_on_an_incident_group_says_correlated_not_proven() -> None:
    """Validates: Requirements 12.8."""
    output = server.explain_link("cascading_failure", "cascade-proc-06", "cascade-net-01")
    group_id = server.analyze_scenario("cascading_failure")["incidents"][0]["group_id"]
    assert output["linked"] is True
    assert output["group_id"] == group_id
    assert output["incident_id"] == CASCADE_INCIDENT_ID
    assert output["shared_keys"] == SHARED_KEYS
    assert output["delta_seconds"] == 5.0
    assert "correlated, not proven" in output["explanation"]
    assert "finding_id" not in output
    _assert_json_safe_and_carefully_worded(output)


def test_explain_link_delta_is_absolute_whatever_the_argument_order() -> None:
    """Validates: Requirements 12.8."""
    forward = server.explain_link("cascading_failure", "cascade-proc-06", "cascade-net-01")
    reverse = server.explain_link("cascading_failure", "cascade-net-01", "cascade-proc-06")
    assert reverse["delta_seconds"] == forward["delta_seconds"] == 5.0
    assert reverse["group_id"] == forward["group_id"]


def test_explain_link_on_a_finding_group_returns_only_the_isolated_signal_text() -> None:
    """Validates: Requirements 12.9."""
    output = server.explain_link("isolated_anomaly", "isolated-net-03", "isolated-net-03")
    assert output["linked"] is True
    assert output["finding_id"] == ISOLATED_FINDING_ID
    assert output["shared_keys"] == SHARED_KEYS
    assert output["delta_seconds"] == 0.0
    assert output["explanation"] == ISOLATED_SIGNAL_TEXT
    assert "incident_id" not in output
    assert "correlated" not in json.dumps(output).lower()
    _assert_json_safe_and_carefully_worded(output)


@pytest.mark.parametrize(
    ("stem", "earlier", "later", "reason"),
    [
        (
            "isolated_anomaly",
            "isolated-net-03",
            "isolated-net-01",
            "isolated-net-01 is in no correlation group",
        ),
        (
            "isolated_anomaly",
            "isolated-net-01",
            "isolated-net-03",
            "isolated-net-01 is in no correlation group",
        ),
        (
            "normal_runtime",
            "normal-proc-01",
            "normal-net-01",
            "neither normal-proc-01 nor normal-net-01 is in a correlation group",
        ),
    ],
)
def test_explain_link_reports_unlinked_known_events_with_a_reason(
    stem: str, earlier: str, later: str, reason: str
) -> None:
    """Validates: Requirements 12.10."""
    output = server.explain_link(stem, earlier, later)
    assert output["linked"] is False
    assert output["reason"] == reason
    assert "explanation" not in output
    _assert_json_safe_and_carefully_worded(output)


@pytest.mark.parametrize(
    ("earlier", "later", "unknown"),
    [
        ("cascade-proc-01", "ghost-event", "ghost-event"),
        ("ghost-event", "cascade-proc-01", "ghost-event"),
        ("isolated-net-03", "cascade-net-01", "isolated-net-03"),
    ],
)
def test_explain_link_rejects_an_unknown_event_id(earlier: str, later: str, unknown: str) -> None:
    """Validates: Requirements 12.10."""
    with pytest.raises(ValueError, match=rf"unknown event '{unknown}'"):
        server.explain_link("cascading_failure", earlier, later)


# --- Scenario argument validation ------------------------------------------------------------

ScenarioCall = Callable[[str], object]
SCENARIO_CALLS: dict[str, ScenarioCall] = {
    "analyze_scenario": lambda scenario: server.analyze_scenario(scenario),
    "get_incident": lambda scenario: server.get_incident(scenario, CASCADE_INCIDENT_ID),
    "explain_link": lambda scenario: server.explain_link(
        scenario, "cascade-proc-01", "cascade-net-01"
    ),
}


@pytest.fixture
def no_pipeline_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if a rejected scenario argument ever reaches the pipeline."""

    def refuse(path: Path) -> object:
        raise AssertionError(f"pipeline must not run for a rejected scenario ({path})")

    monkeypatch.setattr(server, "_result", refuse)


@pytest.mark.usefixtures("no_pipeline_runs")
@pytest.mark.parametrize("tool", SCENARIO_CALLS)
@pytest.mark.parametrize("scenario", ["no_such_scenario", "cascading", "", "Normal Runtime 2"])
def test_unknown_scenario_is_rejected_with_the_valid_names(tool: str, scenario: str) -> None:
    """Validates: Requirements 12.4."""
    with pytest.raises(ValueError, match=r"unknown scenario") as raised:
        SCENARIO_CALLS[tool](scenario)
    for stem in STEMS:
        assert stem in str(raised.value)


@pytest.mark.usefixtures("no_pipeline_runs")
@pytest.mark.parametrize("tool", SCENARIO_CALLS)
@pytest.mark.parametrize(
    "scenario",
    [
        "../scenarios/cascading_failure",
        "scenarios/cascading_failure.jsonl",
        "scenarios\\cascading_failure",
        "..",
        "C:cascading_failure",
        str(SCENARIO_FILES["Cascading Failure"]),
    ],
)
def test_path_like_scenario_is_rejected_without_opening_it(tool: str, scenario: str) -> None:
    """Validates: Requirements 12.4."""
    with pytest.raises(ValueError, match=r"looks like a path"):
        SCENARIO_CALLS[tool](scenario)


@pytest.mark.usefixtures("no_pipeline_runs")
def test_non_string_scenario_is_rejected() -> None:
    """Validates: Requirements 12.4."""
    with pytest.raises(ValueError, match=r"scenario must be a string"):
        server.analyze_scenario(None)  # type: ignore[arg-type]


# --- Bootstrap and launch by absolute path ---------------------------------------------------


def test_ensure_repo_on_path_inserts_the_root_first_when_missing() -> None:
    """Validates: Requirements 12.2."""
    sys_path = ["", "elsewhere"]
    root = server.ensure_repo_on_path(sys_path, MODULE_PATH)
    assert root == ROOT == server.REPO_ROOT
    assert (root / "config.py").is_file()
    assert sys_path == [str(ROOT), "", "elsewhere"]


def test_ensure_repo_on_path_adds_no_duplicate_when_the_root_is_present() -> None:
    """Validates: Requirements 12.2."""
    sys_path = ["elsewhere", str(ROOT)]
    server.ensure_repo_on_path(sys_path, MODULE_PATH)
    server.ensure_repo_on_path(sys_path, MODULE_PATH)
    assert sys_path == ["elsewhere", str(ROOT)]

    empty: list[str] = []
    server.ensure_repo_on_path(empty, MODULE_PATH)
    server.ensure_repo_on_path(empty, MODULE_PATH)
    assert empty == [str(ROOT)]


def test_module_runs_by_absolute_path_from_another_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Validates: Requirements 12.1, 12.2, 13.11."""
    def is_root(entry: object) -> bool:
        return isinstance(entry, str) and bool(entry) and Path(entry) == ROOT

    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if not is_root(entry)])
    monkeypatch.chdir(tmp_path)

    namespace = runpy.run_path(str(MODULE_PATH), run_name="stitchguard_mcp_probe")

    assert namespace["REPO_ROOT"] == ROOT
    assert sys.path[0] == str(ROOT)
    probe = namespace["mcp"]
    assert probe is not server.mcp
    assert probe.name == "stitchguard"
    assert sorted(tool.name for tool in _tools(probe)) == list(TOOL_NAMES)
    # Scenario paths come from the repository root, not from the working directory.
    assert namespace["analyze_scenario"]("cascading_failure")["counts"]["incidents"] == 1


# --- Read-only and droppable boundaries ------------------------------------------------------

MCP_ROOTS = frozenset({"mcp", "mcp_server"})
WRITE_OR_SIMULATE_NAMES = frozenset(
    {
        "SQLiteStorage",
        "approve_and_simulate",
        "decide",
        "simulate",
        "record_action",
        "save_incident",
    }
)


def _root(name: str) -> str:
    return name.split(".", 1)[0]


def mcp_references(tree: ast.AST) -> list[str]:
    """Return every import of ``mcp`` or ``mcp_server`` in ``tree``, at any depth.

    Covers ``import``, ``from ... import``, ``__import__("...")`` and
    ``importlib.import_module("...")`` with a literal module name.
    """
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                f"{node.lineno}: import {alias.name}"
                for alias in node.names
                if _root(alias.name) in MCP_ROOTS
            )
        elif isinstance(node, ast.ImportFrom):
            if not node.level and node.module and _root(node.module) in MCP_ROOTS:
                found.append(f"{node.lineno}: from {node.module} import ...")
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            first = node.args[0]
            if (
                called in {"__import__", "import_module"}
                and isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and _root(first.value) in MCP_ROOTS
            ):
                found.append(f"{node.lineno}: {called}({first.value!r})")
    return found


def _files_outside_mcp_server() -> list[Path]:
    files = [ROOT / "app.py", ROOT / "config.py"]
    for directory in ("core", "ui", "adapters", "database", "tests"):
        files.extend(sorted((ROOT / directory).rglob("*.py")))
    return [path for path in files if path.resolve() != THIS_FILE]


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


@pytest.mark.parametrize(
    "snippet",
    [
        "import mcp",
        "import mcp.types as types",
        "from mcp.server.fastmcp import FastMCP",
        "from mcp_server import stitchguard_mcp",
        "import mcp_server.stitchguard_mcp as server",
        "def load():\n    import mcp\n",
        "__import__('mcp')",
        "import importlib\nimportlib.import_module('mcp_server.stitchguard_mcp')",
    ],
)
def test_mcp_reference_scanner_flags_every_import_form(snippet: str) -> None:
    """Validates: Requirements 12.13."""
    assert mcp_references(ast.parse(snippet))


def test_mcp_reference_scanner_ignores_unrelated_modules() -> None:
    """Validates: Requirements 12.13."""
    snippet = "import mcpx\nfrom core import pipeline\nfrom . import mcp\n__import__('json')\n"
    assert mcp_references(ast.parse(snippet)) == []


def test_mcp_reference_scan_covers_the_application_and_the_other_tests() -> None:
    """Validates: Requirements 12.13."""
    names = {_relative(path) for path in _files_outside_mcp_server()}
    assert {
        "app.py",
        "config.py",
        "core/pipeline.py",
        "database/storage.py",
        "ui/dashboard.py",
        "tests/test_pipeline.py",
        "tests/test_policy_safety.py",
    } <= names
    assert any(name.startswith("adapters/") for name in names)
    assert "tests/test_mcp_server.py" not in names
    assert not any(name.startswith("mcp_server/") for name in names)


@pytest.mark.parametrize("path", _files_outside_mcp_server(), ids=_relative)
def test_no_module_outside_mcp_server_imports_mcp(path: Path) -> None:
    """Validates: Requirements 12.13."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    assert mcp_references(tree) == [], _relative(path)


def test_server_module_imports_no_storage_or_ui_and_names_no_write_or_simulate_call() -> None:
    """Validates: Requirements 12.11."""
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"), filename=str(MODULE_PATH))
    roots: set[str] = set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(_root(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(_root(node.module))
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    assert roots.isdisjoint({"database", "streamlit", "plotly", "ui", "sqlite3"}), roots
    assert names.isdisjoint(WRITE_OR_SIMULATE_NAMES), names & WRITE_OR_SIMULATE_NAMES


# --- Workspace registration ------------------------------------------------------------------


def test_workspace_mcp_config_registers_the_stitchguard_server() -> None:
    """Validates: Requirements 12.12."""
    if not MCP_CONFIG.is_file():
        pytest.skip(".kiro/settings/mcp.json is missing; create it to register the server")
    config = json.loads(MCP_CONFIG.read_text(encoding="utf-8"))
    entry = config["mcpServers"]["stitchguard"]
    assert entry["command"] == "python"
    assert entry["args"] == ["-m", "mcp_server.stitchguard_mcp"]
    assert entry["disabled"] is False
    assert sorted(entry["autoApprove"]) == list(TOOL_NAMES)
