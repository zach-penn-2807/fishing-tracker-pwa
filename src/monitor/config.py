"""Configuration loader for the OAuth 2.0–protected Carp Radar Demo monitoring dashboard."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from src.utils.env_loader import DEFAULT_ENV_FILE, get_env_values

GOOGLE_OAUTH_CLIENT_ID_ENV = "GOOGLE_OAUTH_CLIENT_ID"
GOOGLE_OAUTH_CLIENT_SECRET_ENV = "GOOGLE_OAUTH_CLIENT_SECRET"
MONITOR_SESSION_SECRET_ENV = "MONITOR_SESSION_SECRET"
MONITOR_ALLOWED_EMAILS_ENV = "MONITOR_ALLOWED_EMAILS"
MONITOR_PUBLIC_BASE_URL_ENV = "MONITOR_PUBLIC_BASE_URL"
MONITOR_SESSION_TTL_SECONDS_ENV = "MONITOR_SESSION_TTL_SECONDS"

DEFAULT_MONITOR_SESSION_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days
MIN_SESSION_SECRET_LEN = 32


@dataclass(frozen=True)
class MonitorAuthConfig:
    """Validated Google OAuth 2.0 and email-allowlist config for the monitor service."""

    client_id: str
    client_secret: str
    session_secret: str
    allowed_emails: frozenset[str]
    public_base_url: str | None = None
    session_ttl_seconds: int = DEFAULT_MONITOR_SESSION_TTL_SECONDS

    @property
    def is_configured(self) -> bool:
        """Return True only when all required OAuth, secret, and allowlist settings are valid."""
        return len(self.missing_fields()) == 0

    def missing_fields(self) -> tuple[str, ...]:
        """Return names of missing or invalid required env vars (never leaks secret values)."""
        missing: list[str] = []
        if not self.client_id:
            missing.append(GOOGLE_OAUTH_CLIENT_ID_ENV)
        if not self.client_secret:
            missing.append(GOOGLE_OAUTH_CLIENT_SECRET_ENV)
        if len(self.session_secret) < MIN_SESSION_SECRET_LEN:
            missing.append(f"{MONITOR_SESSION_SECRET_ENV} (min {MIN_SESSION_SECRET_LEN} chars)")
        if not self.allowed_emails:
            missing.append(MONITOR_ALLOWED_EMAILS_ENV)
        return tuple(missing)


def _parse_allowed_emails(raw: str) -> frozenset[str]:
    emails = {
        part.strip().lower()
        for part in (raw or "").split(",")
        if part.strip() and "@" in part.strip()
    }
    return frozenset(emails)


def _parse_session_ttl(raw: str) -> int:
    cleaned = (raw or "").strip()
    if not cleaned:
        return DEFAULT_MONITOR_SESSION_TTL_SECONDS
    try:
        parsed = int(cleaned)
    except ValueError:
        return DEFAULT_MONITOR_SESSION_TTL_SECONDS
    return max(300, min(30 * 24 * 60 * 60, parsed))


def load_monitor_auth_config(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> MonitorAuthConfig:
    """Load monitor OAuth configuration from environment variables or optional local .env.

    Automatically suppresses .env loading under pytest unless allow_dotenv=True.
    """
    values = get_env_values(
        (
            GOOGLE_OAUTH_CLIENT_ID_ENV,
            GOOGLE_OAUTH_CLIENT_SECRET_ENV,
            MONITOR_SESSION_SECRET_ENV,
            MONITOR_ALLOWED_EMAILS_ENV,
            MONITOR_PUBLIC_BASE_URL_ENV,
            MONITOR_SESSION_TTL_SECONDS_ENV,
        ),
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    raw_base = values[MONITOR_PUBLIC_BASE_URL_ENV].rstrip("/")
    return MonitorAuthConfig(
        client_id=values[GOOGLE_OAUTH_CLIENT_ID_ENV],
        client_secret=values[GOOGLE_OAUTH_CLIENT_SECRET_ENV],
        session_secret=values[MONITOR_SESSION_SECRET_ENV],
        allowed_emails=_parse_allowed_emails(values[MONITOR_ALLOWED_EMAILS_ENV]),
        public_base_url=raw_base or None,
        session_ttl_seconds=_parse_session_ttl(values[MONITOR_SESSION_TTL_SECONDS_ENV]),
    )
