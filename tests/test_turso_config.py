"""Headless unit tests for Turso configuration loading and .env safety guards."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from src.database.config import (
    TURSO_TOKEN_ENV,
    TURSO_URL_ENV,
    TursoConfig,
    format_turso_host,
    is_turso_configured,
    load_turso_config,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_libsql_is_declared_in_production_dependencies() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    prod_deps = data.get("project", {}).get("dependencies", [])

    assert any(dep.lower().startswith("libsql") for dep in prod_deps), (
        "libsql must be listed under [project].dependencies in pyproject.toml"
    )


def test_load_turso_config_returns_none_when_unset(tmp_path: Path) -> None:
    missing_env = tmp_path / ".env"
    config = load_turso_config(environ={}, env_file=missing_env, allow_dotenv=True)

    assert config is None
    assert is_turso_configured(environ={}, env_file=missing_env, allow_dotenv=True) is False


def test_load_turso_config_reads_from_environ() -> None:
    env = {
        TURSO_URL_ENV: "  libsql://dad-fishing-zach.turso.io  ",
        TURSO_TOKEN_ENV: "  secret-jwt-token  ",
    }
    config = load_turso_config(environ=env, env_file=None)

    assert config == TursoConfig(
        url="libsql://dad-fishing-zach.turso.io",
        auth_token="secret-jwt-token",
    )
    assert is_turso_configured(environ=env, env_file=None) is True


def test_load_turso_config_reads_local_dotenv_file(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# Local Turso settings\n"
        'export TURSO_DATABASE_URL="libsql://local-dev.turso.io"\n'
        "TURSO_AUTH_TOKEN='dev-token-123'\n",
        encoding="utf-8",
    )

    config = load_turso_config(environ={}, env_file=dotenv, allow_dotenv=True)

    assert config == TursoConfig(
        url="libsql://local-dev.turso.io",
        auth_token="dev-token-123",
    )


def test_environ_overrides_dotenv_values(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "TURSO_DATABASE_URL=libsql://from-dotenv.turso.io\n"
        "TURSO_AUTH_TOKEN=dotenv-token\n",
        encoding="utf-8",
    )
    env = {
        TURSO_URL_ENV: "libsql://from-cloud-run.turso.io",
        TURSO_TOKEN_ENV: "cloud-run-token",
    }

    config = load_turso_config(environ=env, env_file=dotenv, allow_dotenv=True)

    assert config == TursoConfig(
        url="libsql://from-cloud-run.turso.io",
        auth_token="cloud-run-token",
    )


def test_dotenv_is_ignored_automatically_during_pytest(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "TURSO_DATABASE_URL=libsql://real-prod.turso.io\n"
        "TURSO_AUTH_TOKEN=real-prod-token\n",
        encoding="utf-8",
    )
    simulated_pytest_env = {"PYTEST_CURRENT_TEST": "tests/test_example.py::test_x"}

    # allow_dotenv=None (default) must ignore .env when PYTEST_CURRENT_TEST is present
    config = load_turso_config(environ=simulated_pytest_env, env_file=dotenv)

    assert config is None


def test_half_configured_turso_raises_value_error() -> None:
    with pytest.raises(ValueError, match=TURSO_TOKEN_ENV):
        load_turso_config(
            environ={TURSO_URL_ENV: "libsql://dad-fishing.turso.io"},
            env_file=None,
        )

    with pytest.raises(ValueError, match=TURSO_URL_ENV):
        load_turso_config(
            environ={TURSO_TOKEN_ENV: "only-token-set"},
            env_file=None,
        )


def test_invalid_turso_url_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Invalid TURSO_DATABASE_URL"):
        load_turso_config(
            environ={
                TURSO_URL_ENV: "not-a-valid-url",
                TURSO_TOKEN_ENV: "token-123",
            },
            env_file=None,
        )


def test_format_turso_host_extracts_safe_hostname() -> None:
    assert (
        format_turso_host("libsql://dad-fishing-zach.turso.io")
        == "dad-fishing-zach.turso.io"
    )