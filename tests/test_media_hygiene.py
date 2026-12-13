"""Headless hygiene tests for Step 7 catch photo dependencies and ignore rules."""

from __future__ import annotations

import importlib
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _extract_dep_names(dep_strings: list[str]) -> set[str]:
    names: set[str] = set()
    for raw in dep_strings:
        name = raw.split(">=")[0].split("==")[0].split("<")[0].split("~=")[0].strip()
        names.add(name.lower())
    return names


def test_media_dependencies_are_declared_as_production_dependencies() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    prod_deps = _extract_dep_names(pyproject["project"]["dependencies"])

    assert "pillow" in prod_deps
    assert "pillow-heif" in prod_deps
    assert "boto3" in prod_deps


def test_local_media_directory_is_excluded_from_git_and_docker() -> None:
    gitignore_lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    dockerignore_lines = {
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    }

    assert "data/media_local/" in gitignore_lines
    assert "data/media_local/" in dockerignore_lines


def test_media_libraries_are_importable() -> None:
    assert importlib.import_module("PIL.Image") is not None
    assert importlib.import_module("pillow_heif") is not None
    assert importlib.import_module("boto3") is not None