"""Configuration loader for optional Turso cloud database credentials."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from src.utils.env_loader import DEFAULT_ENV_FILE, get_env_values

TURSO_URL_ENV = "TURSO_DATABASE_URL"
TURSO_TOKEN_ENV = "TURSO_AUTH_TOKEN"
VALID_TURSO_SCHEMES = frozenset({"libsql", "https", "http", "ws", "wss"})


@dataclass(frozen=True)
class TursoConfig:
    """Validated connection credentials for a remote Turso/libSQL database."""

    url: str
    auth_token: str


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
    values = get_env_values(
        (TURSO_URL_ENV, TURSO_TOKEN_ENV),
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    url = values[TURSO_URL_ENV]
    token = values[TURSO_TOKEN_ENV]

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