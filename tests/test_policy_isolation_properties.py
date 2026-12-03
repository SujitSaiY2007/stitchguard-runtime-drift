"""Property test for the simulation-only boundary (incident-autopsy-and-safe-response).

Generated snippets embed one Host_API import or call in a varied form (plain,
aliased, dotted, mixed with allowlisted names, relative, ``__import__``,
``importlib``, builtin call or reference, ``builtins`` access, host-module
attribute call), placed at module level or inside up to three nested ``def``,
``async def``, ``class``, ``if``, ``try``, ``while``, ``for`` or ``with`` bodies
and surrounded by allowlisted imports and benign statements. The scanner must
report the injected line. Snippets built only from allowlisted imports and benign
statements must report nothing, and every module in ``SCAN_TARGETS`` (the policy
module) must scan clean. Snippets are parsed, never executed.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from tests.host_api_scan import (
    FORBIDDEN_BUILTINS,
    HOST_API_MODULES,
    POLICY_IMPORT_ALLOWLIST,
    ROOT,
    SCAN_TARGETS,
    scan_file,
    scan_source,
)
from tests.strategies_autopsy import safe_tokens

_MARK = "  # injected Host_API form"

_ALLOWED_MODULES = st.sampled_from(sorted(POLICY_IMPORT_ALLOWLIST - {"__future__"}))
_FORBIDDEN_NAMES = st.sampled_from(sorted(FORBIDDEN_BUILTINS))
_HOST_MODULES = st.sampled_from(sorted(HOST_API_MODULES))

# Non-allowlisted modules beyond the glossary list, including parents and
# near-miss spellings of allowlisted names; the allowlist must reject them all.
_OTHER_MODULES = (
    "builtins",
    "sys",
    "io",
    "json",
    "pathlib",
    "tempfile",
    "threading",
    "asyncio",
    "http.client",
    "urllib.request",
    "collections",
    "core",
    "core.pipeline",
    "core.event_schemas",
    "database.storage",
    "typing_extensions",
    "pydantic_core",
    "datetimes",
)
_BAD_MODULES = st.one_of(
    _HOST_MODULES,
    st.sampled_from(_OTHER_MODULES),
    safe_tokens.map(lambda token: f"mod_{token}"),
)
_ALIASES = safe_tokens.map(lambda token: f"alias_{token}")
_NAMES = safe_tokens.map(lambda token: f"name_{token}")
_PACKAGES = safe_tokens.map(lambda token: f"pkg_{token}")
_HOST_ATTRIBUTES = st.sampled_from(
    (
        "system",
        "kill",
        "popen",
        "run",
        "Popen",
        "rmtree",
        "socket",
        "raise_signal",
        "CDLL",
        "Process",
        "import_module",
        "getenv",
    )
)

_BUILTIN_CALLS = {
    "__import__": '__import__("os")',
    "eval": 'eval("1 + 1")',
    "exec": 'exec("value = 1")',
    "compile": 'compile("1", "<snippet>", "eval")',
    "open": 'open("evidence.txt", "w")',
    "breakpoint": "breakpoint()",
}

_FORBIDDEN_LINES = st.one_of(
    # Imports in every supported form.
    st.builds("import {}".format, _BAD_MODULES),
    st.builds("import {} as {}".format, _BAD_MODULES, _ALIASES),
    st.builds("import {}.sub_{}".format, _BAD_MODULES, safe_tokens),
    st.builds("import {}, {}".format, _ALLOWED_MODULES, _BAD_MODULES),
    st.builds("from {} import {}".format, _BAD_MODULES, _NAMES),
    st.builds("from {} import {} as {}".format, _BAD_MODULES, _NAMES, _ALIASES),
    st.builds("from core import event_schema, {}".format, _NAMES),
    st.builds("from collections import abc, {}".format, _NAMES),
    st.builds("from .{} import {}".format, _PACKAGES, _NAMES),
    st.builds("from . import {}".format, _NAMES),
    # Dynamic imports.
    st.builds('{} = __import__("{}")'.format, _ALIASES, _BAD_MODULES),
    st.builds('importlib.import_module("{}")'.format, _BAD_MODULES),
    st.builds('{} = importlib.util.find_spec("{}")'.format, _ALIASES, _BAD_MODULES),
    # Builtin calls and references.
    st.sampled_from(tuple(_BUILTIN_CALLS[name] for name in sorted(FORBIDDEN_BUILTINS))),
    st.builds("{} = {}".format, _ALIASES, _FORBIDDEN_NAMES),
    st.builds('getattr(__builtins__, "{}")("1")'.format, _FORBIDDEN_NAMES),
    st.builds('builtins.{}("1")'.format, _FORBIDDEN_NAMES),
    st.builds("{} = {}.__builtins__".format, _ALIASES, _NAMES),
    # Host-module attribute calls and references, with the import elsewhere.
    st.builds('{}.{}("x")'.format, _HOST_MODULES, _HOST_ATTRIBUTES),
    st.builds("{} = {}.{}".format, _ALIASES, _HOST_MODULES, _HOST_ATTRIBUTES),
)

_CLEAN_IMPORT_LINES = st.one_of(
    st.builds("import {}".format, _ALLOWED_MODULES),
    st.builds("import {} as {}".format, _ALLOWED_MODULES, _ALIASES),
    st.builds("from {} import {}".format, _ALLOWED_MODULES, _NAMES),
    st.builds("from {} import {} as {}".format, _ALLOWED_MODULES, _NAMES, _ALIASES),
    st.sampled_from(
        ("from collections import abc", "from core import event_schema", "import __future__")
    ),
)
_NOISE_LINES = st.sampled_from(
    (
        "pass",
        "total = 1 + 2",
        "pairs = sorted([(2, 'b'), (1, 'a')])",
        "label = 'SIMULATION ONLY'",
        "count = len((1, 2, 3))",
        "flag = isinstance(count, int)",
        "state = {'state': 'healthy'}.get('state')",
    )
)
_CLEAN_LINES = st.one_of(_CLEAN_IMPORT_LINES, _NOISE_LINES)

_WRAPPERS = ("def", "async def", "class", "if", "try", "while", "for", "with")
_HEADERS = {
    "def": "def outer_{depth}():",
    "async def": "async def task_{depth}():",
    "class": "class Holder{depth}:",
    "if": "if feature_enabled:",
    "while": "while False:",
    "for": "for item in ():",
    "with": "with suppress_errors():",
}


def _wrap(body: list[str], wrapper: str, depth: int) -> list[str]:
    """Indent ``body`` under one compound statement."""
    inner = [f"    {line}" for line in body]
    if wrapper == "try":
        return ["try:", *inner, "except Exception:", "    pass"]
    return [_HEADERS[wrapper].format(depth=depth), *inner]


@st.composite
def _snippets(draw: st.DrawFn, target: st.SearchStrategy[str] | None) -> str:
    """Draw a module: optional future import, allowlisted preamble, nested body.

    With ``target``, the body holds exactly one drawn line tagged with ``_MARK``.
    """
    preamble = ["from __future__ import annotations"] if draw(st.booleans()) else []
    preamble += draw(st.lists(_CLEAN_IMPORT_LINES, max_size=2))
    before = draw(st.lists(_CLEAN_LINES, max_size=2))
    after = draw(st.lists(_CLEAN_LINES, max_size=2))
    middle = [draw(target) + _MARK] if target is not None else []
    lines = [*before, *middle, *after] or ["pass"]
    wrappers = draw(st.lists(st.sampled_from(_WRAPPERS), max_size=3))
    for depth, wrapper in enumerate(reversed(wrappers)):
        lines = _wrap(lines, wrapper, depth)
    return "\n".join([*preamble, *lines]) + "\n"


def _injected_line(source: str) -> int:
    """Return the 1-based line number of the tagged line."""
    return next(
        number for number, line in enumerate(source.splitlines(), 1) if line.endswith(_MARK)
    )


# Feature: incident-autopsy-and-safe-response, Property 1: The host-API scanner has
# no blind spots and the policy module is clean
@settings(max_examples=50)
@given(forbidden=_snippets(_FORBIDDEN_LINES), clean=_snippets(None))
def test_host_api_scanner_has_no_blind_spots_and_policy_module_is_clean(
    forbidden: str, clean: str
) -> None:
    """**Validates: Requirements 5.1, 5.2, 13.2**"""
    # 5.2, 13.2: every injected Host_API form is reported on its own line.
    line = _injected_line(forbidden)
    findings = scan_source(forbidden)
    assert any(finding.line == line for finding in findings), (
        f"no finding on line {line}:\n{forbidden}\nfindings: {[str(f) for f in findings]}"
    )

    # 5.1: allowlisted imports and benign code are never reported.
    clean_findings = scan_source(clean)
    assert clean_findings == (), f"{clean}\nfindings: {[str(f) for f in clean_findings]}"

    # 5.1, 5.2, 13.2: the policy module has no finding.
    for target in SCAN_TARGETS:
        target_findings = scan_file(ROOT / target)
        assert target_findings == (), f"{target}: {[str(f) for f in target_findings]}"
