"""Best-effort, non-blocking security notifications via ntfy.sh (stdlib only)."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

OWNER_NOTIFY_NTFY_URL_ENV = "OWNER_NOTIFY_NTFY_URL"
DEFAULT_ENV_FILE = Path(".env")
DEFAULT_NOTIFY_TIMEOUT_SECONDS = 3.0
VALID_NTFY_SCHEMES = frozenset({"https", "http"})

UrlOpener = Callable[..., Any]


@dataclass(frozen=True)
class NotificationConfig:
    """Validated ntfy.sh topic endpoint configuration."""

    ntfy_url: str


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


def is_valid_ntfy_url(url: str | None) -> bool:
    """Return True if url is an http(s) URL with a host and non-empty topic path."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in VALID_NTFY_SCHEMES or not parsed.netloc:
        return False
    return bool(parsed.path.strip("/"))


def load_notification_config(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> NotificationConfig | None:
    """Load the optional OWNER_NOTIFY_NTFY_URL from environment variables or local .env.

    Returns None if unset or malformed so notifications degrade safely without crashing.
    """
    env_map = os.environ if environ is None else environ
    raw_url = str(env_map.get(OWNER_NOTIFY_NTFY_URL_ENV, "")).strip()

    use_dotenv = (
        not _is_running_under_pytest(env_map) if allow_dotenv is None else allow_dotenv
    )
    if use_dotenv and env_file is not None and not raw_url:
        dotenv_values = _parse_env_file(Path(env_file))
        raw_url = dotenv_values.get(OWNER_NOTIFY_NTFY_URL_ENV, "").strip()

    if not is_valid_ntfy_url(raw_url):
        return None
    return NotificationConfig(ntfy_url=raw_url)


def _format_utc_timestamp(now: datetime | None = None) -> str:
    current = datetime.now(UTC) if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def send_ntfy_alert(
    *,
    title: str,
    message: str,
    priority: str = "default",
    tags: str = "",
    config: NotificationConfig | None = None,
    timeout_seconds: float = DEFAULT_NOTIFY_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
) -> bool:
    """Send a best-effort push notification to ntfy.sh; never raises on network errors."""
    resolved = config if config is not None else load_notification_config()
    if resolved is None:
        return False

    headers = {
        "Title": title,
        "Priority": priority,
        "Content-Type": "text/plain; charset=utf-8",
    }
    if tags:
        headers["Tags"] = tags

    req = Request(
        resolved.ntfy_url,
        data=message.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    open_fn = opener or urlopen

    try:
        response = open_fn(req, timeout=timeout_seconds)
        if hasattr(response, "__enter__"):
            with response:
                status = getattr(response, "status", 200)
                return 200 <= int(status) < 300
        status = getattr(response, "status", 200)
        return 200 <= int(status) < 300
    except Exception:
        return False


def notify_owner_login_success(
    *,
    now: datetime | None = None,
    config: NotificationConfig | None = None,
    timeout_seconds: float = DEFAULT_NOTIFY_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
) -> bool:
    """Alert the owner when a browser successfully unlocks Live Mode via passphrase."""
    stamp = _format_utc_timestamp(now)
    return send_ntfy_alert(
        title="Dad Fishing PWA: Owner Login",
        message=(
            f"Live Mode was unlocked via passphrase at {stamp}. "
            "If this was not Dad or you, rotate LIVE_ACCESS_PIN_HASH immediately."
        ),
        priority="default",
        tags="key,fish",
        config=config,
        timeout_seconds=timeout_seconds,
        opener=opener,
    )


def notify_owner_lockout_triggered(
    *,
    failed_attempts: int,
    lockout_seconds: int,
    now: datetime | None = None,
    config: NotificationConfig | None = None,
    timeout_seconds: float = DEFAULT_NOTIFY_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
) -> bool:
    """Alert the owner when repeated failed passphrase attempts trigger a lockout."""
    stamp = _format_utc_timestamp(now)
    return send_ntfy_alert(
        title="Dad Fishing PWA: Owner Lockout Triggered",
        message=(
            f"{failed_attempts} failed Owner Access attempts triggered a {lockout_seconds}s "
            f"lockout at {stamp}."
        ),
        priority="high",
        tags="rotating_light,lock",
        config=config,
        timeout_seconds=timeout_seconds,
        opener=opener,
    )