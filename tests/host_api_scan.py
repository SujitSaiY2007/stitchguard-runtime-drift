"""AST scanner that flags Host_API imports and calls (incident-autopsy-and-safe-response).

The scanner backs Property 1 and requirement 5: the policy module may import only
the allowlisted modules and may not reach the host through any import, alias,
nested scope, ``__import__``, ``importlib`` or builtin. It walks every node of
the tree, so imports inside functions, classes, ``if`` and ``try`` bodies are
found as well as module-level ones.

What it reports:

* ``import``: an ``import`` or ``from ... import`` whose module is not in the
  allowlist, at any depth and under any alias. ``from pkg import mod`` is allowed
  when ``pkg.mod`` is allowlisted (for example ``from collections import abc``).
* ``relative-import``: any relative import (``from . import x``); it cannot be
  checked against the allowlist.
* ``forbidden-builtin``: any reference to ``__import__``, ``eval``, ``exec``,
  ``compile``, ``open`` or ``breakpoint``. A reference is enough, so
  ``run = eval`` is reported as well as ``eval("1")``.
* ``builtins-reference``: any reference to ``builtins`` or ``__builtins__``, and
  attribute access to ``.__builtins__`` or ``.__import__``.
* ``host-api-reference``: any reference to a Host_API module name (``os``,
  ``subprocess``, ``importlib`` and the rest of ``HOST_API_MODULES``), which
  covers attribute calls such as ``os.system(...)`` and
  ``importlib.import_module(...)`` even when the import itself is hidden.

The scanner only parses source text. It never imports or executes the code it
scans.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Requirement 5.1: the only modules core/policy_engine.py may import.
POLICY_IMPORT_ALLOWLIST: frozenset[str] = frozenset(
    {
        "__future__",
        "collections.abc",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "pydantic",
        "core.event_schema",
    }
)

# Glossary Host_API modules. Any reference to these names is reported.
HOST_API_MODULES: frozenset[str] = frozenset(
    {
        "subprocess",
        "os",
        "signal",
        "socket",
        "shutil",
        "ctypes",
        "multiprocessing",
        "importlib",
    }
)

# Glossary Host_API builtins, plus breakpoint (it can start an interactive debugger).
FORBIDDEN_BUILTINS: frozenset[str] = frozenset(
    {"__import__", "eval", "exec", "compile", "open", "breakpoint"}
)

BUILTINS_NAMES: frozenset[str] = frozenset({"builtins", "__builtins__"})
FORBIDDEN_ATTRIBUTES: frozenset[str] = frozenset({"__builtins__", "__import__"})

# Modules that must scan clean. A future split of the simulator only adds a path.
SCAN_TARGETS: tuple[str, ...] = ("core/policy_engine.py",)


@dataclass(frozen=True)
class Finding:
    """One reported Host_API import or reference."""

    line: int
    col: int
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.line}:{self.col} {self.kind}: {self.detail}"


def _import_findings(node: ast.Import, allowlist: frozenset[str]) -> list[Finding]:
    return [
        Finding(node.lineno, node.col_offset, "import", f"import {alias.name}")
        for alias in node.names
        if alias.name not in allowlist
    ]


def _import_from_findings(node: ast.ImportFrom, allowlist: frozenset[str]) -> list[Finding]:
    if node.level:
        dots = "." * node.level
        return [
            Finding(
                node.lineno,
                node.col_offset,
                "relative-import",
                f"from {dots}{node.module or ''} import "
                + ", ".join(alias.name for alias in node.names),
            )
        ]
    module = node.module or ""
    if module in allowlist:
        return []
    return [
        Finding(node.lineno, node.col_offset, "import", f"from {module} import {alias.name}")
        for alias in node.names
        if f"{module}.{alias.name}" not in allowlist
    ]


def _name_findings(node: ast.Name) -> list[Finding]:
    if node.id in FORBIDDEN_BUILTINS:
        return [Finding(node.lineno, node.col_offset, "forbidden-builtin", node.id)]
    if node.id in BUILTINS_NAMES:
        return [Finding(node.lineno, node.col_offset, "builtins-reference", node.id)]
    if node.id in HOST_API_MODULES:
        return [Finding(node.lineno, node.col_offset, "host-api-reference", node.id)]
    return []


def _node_findings(node: ast.AST, allowlist: frozenset[str]) -> list[Finding]:
    if isinstance(node, ast.Import):
        return _import_findings(node, allowlist)
    if isinstance(node, ast.ImportFrom):
        return _import_from_findings(node, allowlist)
    if isinstance(node, ast.Name):
        return _name_findings(node)
    if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRIBUTES:
        return [Finding(node.lineno, node.col_offset, "builtins-reference", f".{node.attr}")]
    return []


def scan_tree(
    tree: ast.AST, *, allowlist: Iterable[str] = POLICY_IMPORT_ALLOWLIST
) -> tuple[Finding, ...]:
    """Return every finding in ``tree``, sorted by position."""
    allowed = frozenset(allowlist)
    findings = [finding for node in ast.walk(tree) for finding in _node_findings(node, allowed)]
    return tuple(sorted(findings, key=lambda f: (f.line, f.col, f.kind, f.detail)))


def scan_source(
    source: str,
    *,
    allowlist: Iterable[str] = POLICY_IMPORT_ALLOWLIST,
    filename: str = "<source>",
) -> tuple[Finding, ...]:
    """Parse ``source`` (never execute it) and return its findings.

    Raises:
        SyntaxError: ``source`` is not valid Python.
    """
    return scan_tree(ast.parse(source, filename=filename), allowlist=allowlist)


def scan_file(
    path: Path, *, allowlist: Iterable[str] = POLICY_IMPORT_ALLOWLIST
) -> tuple[Finding, ...]:
    """Return the findings for one source file."""
    return scan_source(path.read_text(encoding="utf-8"), allowlist=allowlist, filename=str(path))
