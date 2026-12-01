"""Repository-level smoke checks used by the initial CI commit."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_kiro_workspace_directories_exist() -> None:
    """Kiro specifications and steering must remain tracked in the repository."""
    assert (ROOT / ".kiro" / "specs").is_dir()
    assert (ROOT / ".kiro" / "steering").is_dir()
    assert (ROOT / ".kiro" / "hooks").is_dir()


def test_project_license_is_present() -> None:
    """The project keeps the existing Apache-2.0 license file."""
    assert (ROOT / "LICENSE").is_file()
