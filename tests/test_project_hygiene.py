"""Headless hygiene tests for project configuration and dependencies."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib

REPO_ROOT = Path(__file__).resolve().parent.parent


def _extract_package_name(requirement: str) -> str:
    """Return the normalized lowercase package name from a PEP 508 dependency string."""
    match = re.match(r"^\s*([A-Za-z0-9._-]+)", requirement)
    return match.group(1).lower().replace("_", "-") if match else ""


def test_deprecated_v1_dependencies_removed_from_pyproject() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    raw_deps = data.get("project", {}).get("dependencies", [])
    dep_names = {_extract_package_name(dep) for dep in raw_deps}

    assert "folium" not in dep_names
    assert "streamlit-folium" not in dep_names
    assert "streamlit" in dep_names