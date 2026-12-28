"""Headless hygiene tests for project configuration and dependencies."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _extract_package_name(requirement: str) -> str:
    """Return the normalized lowercase package name from a PEP 508 dependency string."""
    match = re.match(r"^\s*([A-Za-z0-9._-]+)", requirement)
    return match.group(1).lower().replace("_", "-") if match else ""


def test_legacy_ui_and_deprecated_dependencies_removed_from_pyproject() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    raw_deps = data.get("project", {}).get("dependencies", [])
    dep_names = {_extract_package_name(dep) for dep in raw_deps}

    for removed in ("folium", "streamlit-folium", "streamlit", "streamlit-js-eval", "plotly"):
        assert removed not in dep_names, f"Legacy dependency {removed!r} must not be in pyproject.toml"
    assert "fastapi" in dep_names
    assert "uvicorn" in dep_names