"""Configuration loader for the dedicated Demo telemetry database (Turso or local SQLite)."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from src.utils.env_loader import DEFAULT_ENV_FILE, get_env_values

TELEMETRY_DATABASE_URL_ENV = "TELEMETRY_DATABASE_URL"
TELEMETRY_AUTH_TOKEN_ENV = "TELEMETRY_AUTH_TOKEN"
TELEMETRY_LOCAL_DB_PATH_ENV = "TELEMETRY_LOCAL_DB_PATH"
TELEMETRY_HASH_SALT_ENV = "TELEMETRY_HASH_SALT"

VALID_TELEMETRY_SCHEMES = frozenset({"libsql", "https", "http", "ws", "wss"})
_EPHEMERAL_FALLBACK_SALT = secrets.token_bytes(32)


@dataclass(frozen=True)
class TelemetryConfig:
    """Validated connection and hashing configuration for the Demo telemetry store."""

    url: str | None
    auth_token: str | None
    local_db_path: Path | None
    hash_salt: bytes

    @property
    def is_turso(self) -> bool:
        """Return True when backed by a remote Turso/libSQL telemetry database."""
        return bool(self.url and self.auth_token)

    @property
    def backend_label(self) -> str:
        """Return a secret-free description of the active telemetry backend."""
        if self.is_turso and self.url:
            parsed = urlparse(self.url)
            return f"Turso ({parsed.netloc or 'remote'})"
        if self.local_db_path is not None:
            return f"SQLite ({self.local_db_path})"
        return "Disabled"


def _derive_hash_salt(raw_salt: str, auth_token: str) -> bytes:
    """Derive a stable 32-byte HMAC salt for irreversible visitor IP hashing."""
    if raw_salt:
        return hashlib.sha256(f"carp-radar-telemetry-salt-v1:{raw_salt}".encode()).digest()
    if auth_token:
        return hashlib.sha256(f"carp-radar-telemetry-ip-hash-v1:{auth_token}".encode()).digest()
    return _EPHEMERAL_FALLBACK_SALT


def load_telemetry_config(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> TelemetryConfig | None:
    """Resolve isolated telemetry credentials from environment variables or a local .env file.

    Returns:
        TelemetryConfig if complete Turso telemetry creds or TELEMETRY_LOCAL_DB_PATH are set.
        None if neither is configured (telemetry stays cleanly disabled).

    Raises:
        ValueError: If only one of TELEMETRY_DATABASE_URL / TELEMETRY_AUTH_TOKEN is set,
            or if TELEMETRY_DATABASE_URL has an invalid scheme or missing host.
    """
    values = get_env_values(
        (
            TELEMETRY_DATABASE_URL_ENV,
            TELEMETRY_AUTH_TOKEN_ENV,
            TELEMETRY_LOCAL_DB_PATH_ENV,
            TELEMETRY_HASH_SALT_ENV,
        ),
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    url = values[TELEMETRY_DATABASE_URL_ENV]
    token = values[TELEMETRY_AUTH_TOKEN_ENV]
    local_path_raw = values[TELEMETRY_LOCAL_DB_PATH_ENV]
    raw_salt = values[TELEMETRY_HASH_SALT_ENV]

    if url or token:
        if not url or not token:
            missing = TELEMETRY_DATABASE_URL_ENV if not url else TELEMETRY_AUTH_TOKEN_ENV
            raise ValueError(
                f"Incomplete telemetry configuration: {missing} is missing. "
                f"Set both {TELEMETRY_DATABASE_URL_ENV} and {TELEMETRY_AUTH_TOKEN_ENV}, "
                "or unset both to disable remote telemetry."
            )
        parsed = urlparse(url)
        if parsed.scheme not in VALID_TELEMETRY_SCHEMES or not parsed.netloc:
            raise ValueError(
                f"Invalid {TELEMETRY_DATABASE_URL_ENV}: expected a libsql:// or https:// URL "
                "with a hostname."
            )
        return TelemetryConfig(
            url=url,
            auth_token=token,
            local_db_path=None,
            hash_salt=_derive_hash_salt(raw_salt, token),
        )

    if local_path_raw:
        local_path = Path(local_path_raw)
        return TelemetryConfig(
            url=None,
            auth_token=None,
            local_db_path=local_path,
            hash_salt=_derive_hash_salt(raw_salt, ""),
        )

    return None
