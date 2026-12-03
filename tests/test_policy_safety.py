"""Static safety checks against destructive host operations."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE_ROOTS = ("adapters", "core", "database", "ui", "mcp_server")


def test_application_modules_do_not_import_subprocess_or_host_mutation_apis() -> None:
    """Core application modules must remain simulation-only."""
    source_files = [ROOT / "app.py"]
    for directory in CODE_ROOTS:
        source_files.extend((ROOT / directory).rglob("*.py"))

    for path in source_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(alias.name != "subprocess" for alias in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "subprocess", path
                if node.module == "os":
                    imported_names = {alias.name for alias in node.names}
                    assert not imported_names.intersection({"kill", "system", "popen"}), path
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                    assert node.func.attr not in {"kill", "system", "popen"}, path
