"""Configuration loader for optional Turso cloud database credentials."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

TURSO_URL_ENV = "TURSO_DATABASE_URL"
TURSO_TOKEN_ENV = "TURSO_AUTH_TOKEN"
DEFAULT_ENV_FILE = Path(".env")
VALID_TURSO_SCHEMES = frozenset({"libsql", "https", "http", "ws", "wss"})


@dataclass(frozen=True)
class TursoConfig:
    """Validated connection credentials for a remote Turso/libSQL database."""

    url: str
    auth_token: str


def _is_running_under_pytest(environ: Mapping[str, str]) -> bool:
    """Return True when executing inside a pytest run."""
    return "PYTEST_CURRENT_TEST" in environ


def _parse_env_file(env_file: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE pairs from a local .env file without extra dependencies."""
    if not env_file.exists():
        return {}

    parsed: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and (
            (value.startswith('"') and value.endswith('"'))
            or (value.startswith("'") and value.endswith("'"))
        ):
            value = value[1:-1]

        if key:
            parsed[key] = value

    return parsed


def load_turso_config(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> TursoConfig | None:
    """Resolve Turso credentials from environment variables or a local .env file.

    Returns:
        TursoConfig if both TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are configured.
        None if neither is configured (signalling transparent fallback to local SQLite).

    Raises:
        ValueError: If only one of the two variables is set, or if the URL format is invalid.
    """
    env_map = os.environ if environ is None else environ
    url = str(env_map.get(TURSO_URL_ENV, "")).strip()
    token = str(env_map.get(TURSO_TOKEN_ENV, "")).strip()

    use_dotenv = (
        not _is_running_under_pytest(env_map) if allow_dotenv is None else allow_dotenv
    )
    if use_dotenv and env_file is not None and (not url or not token):
        dotenv_values = _parse_env_file(Path(env_file))
        if not url:
            url = dotenv_values.get(TURSO_URL_ENV, "").strip()
        if not token:
            token = dotenv_values.get(TURSO_TOKEN_ENV, "").strip()

    if not url and not token:
        return None

    if not url or not token:
        missing = TURSO_URL_ENV if not url else TURSO_TOKEN_ENV
        raise ValueError(
            f"Incomplete Turso configuration: {missing} is missing. "
            f"Set both {TURSO_URL_ENV} and {TURSO_TOKEN_ENV}, or unset both to use local SQLite."
        )

    parsed = urlparse(url)
    if parsed.scheme not in VALID_TURSO_SCHEMES or not parsed.netloc:
        raise ValueError(
            f"Invalid {TURSO_URL_ENV}: expected a libsql:// or https:// URL with a hostname."
        )

    return TursoConfig(url=url, auth_token=token)


def is_turso_configured(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> bool:
    """Return True when complete Turso credentials are available."""
    return (
        load_turso_config(
            environ=environ,
            env_file=env_file,
            allow_dotenv=allow_dotenv,
        )
        is not None
    )


def format_turso_host(url: str) -> str:
    """Return a safe, display-friendly hostname for UI status labels (never includes secrets)."""
    parsed = urlparse(url)
    return parsed.netloc or url