"""Thread-safe stateless HTTP visitor store and signed Demo cookie helpers."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.demo_sandbox import (
    DEFAULT_MAX_AGE_SECONDS,
    DEMO_DB_PREFIX,
    DEMO_DB_SUFFIX,
)
from src.utils.auth import is_valid_pin_hash_format

DEMO_SESSION_COOKIE_NAME = "fishing_demo_sid"
ENV_MODE_COOKIE_NAME = "fishing_env_mode"
DEMO_TOKEN_VERSION = "d1"

DEFAULT_DEMO_COOKIE_TTL_SECONDS = DEFAULT_MAX_AGE_SECONDS  # 60 minutes sliding idle TTL
DEFAULT_LOCKOUT_TTL_SECONDS = DEFAULT_MAX_AGE_SECONDS
MAX_LOCKOUT_BUCKETS = 2048

_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_LOCKED_UNTIL_KEY = "auth_locked_until_ts"
_PROCESS_FALLBACK_KEY = secrets.token_bytes(32)


def _now_unix(now: datetime | None = None) -> float:
    current = datetime.now(UTC) if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.timestamp()


def derive_demo_signing_key(
    stored_hash: str | None,
    *,
    fallback_key: bytes | None = None,
) -> bytes:
    """Derive a domain-separated 32-byte HMAC key for ``fishing_demo_sid`` cookies.

    Uses ``LIVE_ACCESS_PIN_HASH`` when configured (with a distinct prefix so it never
    collides with the owner token key), and falls back automatically to an ephemeral
    process-local secret when running in fail-safe Demo Mode without a configured hash.
    """
    if is_valid_pin_hash_format(stored_hash):
        assert stored_hash is not None
        material = f"dad-fishing-pwa-demo-sid-{DEMO_TOKEN_VERSION}:{stored_hash.strip()}".encode()
        return hashlib.sha256(material).digest()

    if fallback_key is not None:
        if not fallback_key:
            raise ValueError("fallback_key must be non-empty bytes.")
        return fallback_key
    return _PROCESS_FALLBACK_KEY


def sign_demo_session_id(
    session_id: str,
    stored_hash: str | None,
    *,
    fallback_key: bytes | None = None,
) -> str:
    """Sign a validated Demo sandbox session ID for tamper-proof cookie storage."""
    cleaned = session_id.strip()
    if not _SAFE_SESSION_ID_RE.match(cleaned):
        raise ValueError(f"Invalid demo session identifier: {session_id!r}")

    key = derive_demo_signing_key(stored_hash, fallback_key=fallback_key)
    payload = f"{DEMO_TOKEN_VERSION}.{cleaned}"
    signature = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_demo_session_token(
    token: str | None,
    stored_hash: str | None,
    *,
    fallback_key: bytes | None = None,
) -> str | None:
    """Verify a signed ``fishing_demo_sid`` cookie and return the safe session ID, or None."""
    if not token or not isinstance(token, str):
        return None

    parts = token.strip().split(".")
    if len(parts) != 3:
        return None

    version, session_id, provided_sig = parts
    if version != DEMO_TOKEN_VERSION or not provided_sig:
        return None
    if not _SAFE_SESSION_ID_RE.match(session_id):
        return None

    key = derive_demo_signing_key(stored_hash, fallback_key=fallback_key)
    payload = f"{version}.{session_id}"
    expected_sig = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, provided_sig.lower()):
        return None
    return session_id


def extract_client_ip(
    headers: Mapping[str, str],
    client_host: str | None = None,
) -> str:
    """Resolve the caller IP address safely behind Google Cloud Run's front-end proxy.

    Cloud Run appends the real client IP as the right-most entry in ``X-Forwarded-For``,
    so reading the right-most non-empty hop prevents callers from bypassing the owner
    lockout by prepending spoofed forwarded IPs.
    """
    forwarded_for: str | None = None
    for key, value in headers.items():
        if key.lower() == "x-forwarded-for":
            forwarded_for = value
            break

    if forwarded_for:
        hops = [hop.strip() for hop in forwarded_for.split(",") if hop.strip()]
        if hops:
            return hops[-1]

    if client_host and client_host.strip():
        return client_host.strip()
    return "unknown"


def _extract_demo_session_id_from_path(path: Path | str) -> str | None:
    name = Path(path).name
    if not (name.startswith(DEMO_DB_PREFIX) and name.endswith(DEMO_DB_SUFFIX)):
        return None
    session_id = name[len(DEMO_DB_PREFIX) : -len(DEMO_DB_SUFFIX)]
    return session_id if _SAFE_SESSION_ID_RE.match(session_id) else None


class VisitorSessionStore:
    """Thread-safe, TTL-pruned in-process store for Demo visitor state and IP lockouts."""

    def __init__(
        self,
        *,
        demo_ttl_seconds: int = DEFAULT_DEMO_COOKIE_TTL_SECONDS,
        lockout_ttl_seconds: int = DEFAULT_LOCKOUT_TTL_SECONDS,
        max_lockout_buckets: int = MAX_LOCKOUT_BUCKETS,
        fallback_signing_key: bytes | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._demo_ttl_seconds = max(1, int(demo_ttl_seconds))
        self._lockout_ttl_seconds = max(1, int(lockout_ttl_seconds))
        self._max_lockout_buckets = max(1, int(max_lockout_buckets))
        self._fallback_signing_key = (
            fallback_signing_key if fallback_signing_key is not None else secrets.token_bytes(32)
        )
        self._demo_states: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lockout_states: dict[str, tuple[float, dict[str, Any]]] = {}

    @property
    def fallback_signing_key(self) -> bytes:
        """Return this store's per-app ephemeral signing key for fail-safe Demo cookies."""
        return self._fallback_signing_key

    def get_demo_state(
        self,
        session_id: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Fetch an active Demo visitor state dict (touching last-seen), or None if absent/expired."""
        now_ts = _now_unix(now)
        with self._lock:
            entry = self._demo_states.get(session_id)
            if entry is None:
                return None
            last_seen, state = entry
            if (now_ts - last_seen) > self._demo_ttl_seconds:
                self._demo_states.pop(session_id, None)
                return None
            self._demo_states[session_id] = (now_ts, state)
            return state

    def bind_demo_state(
        self,
        session_id: str,
        state: dict[str, Any],
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Store or refresh a Demo visitor's state dict under its verified session ID."""
        now_ts = _now_unix(now)
        with self._lock:
            self._demo_states[session_id] = (now_ts, state)
            return state

    def drop_demo_state(self, session_id: str | None) -> bool:
        """Immediately remove a Demo visitor's state entry (e.g., on Owner unlock)."""
        if not session_id:
            return False
        with self._lock:
            return self._demo_states.pop(session_id, None) is not None

    def evict_demo_paths(self, deleted_paths: Iterable[Path | str]) -> int:
        """Drop in-memory visitor records for any Demo SQLite files evicted from disk."""
        removed = 0
        with self._lock:
            for path in deleted_paths:
                sid = _extract_demo_session_id_from_path(path)
                if sid and self._demo_states.pop(sid, None) is not None:
                    removed += 1
        return removed

    def get_lockout_state(
        self,
        client_ip: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Return (creating if needed) the mutable lockout counter dict for ``client_ip``."""
        now_ts = _now_unix(now)
        bucket_key = client_ip.strip() or "unknown"
        with self._lock:
            self._prune_lockouts_unlocked(now_ts)
            entry = self._lockout_states.get(bucket_key)
            if entry is not None:
                _, state = entry
                self._lockout_states[bucket_key] = (now_ts, state)
                return state

            if len(self._lockout_states) >= self._max_lockout_buckets:
                self._evict_oldest_lockout_unlocked(now_ts)

            state: dict[str, Any] = {}
            self._lockout_states[bucket_key] = (now_ts, state)
            return state

    def prune_stale(self, *, now: datetime | None = None) -> tuple[int, int]:
        """Prune expired Demo visitor states and expired IP lockout buckets."""
        now_ts = _now_unix(now)
        with self._lock:
            expired_demos = [
                sid
                for sid, (last_seen, _) in self._demo_states.items()
                if (now_ts - last_seen) > self._demo_ttl_seconds
            ]
            for sid in expired_demos:
                self._demo_states.pop(sid, None)

            removed_lockouts = self._prune_lockouts_unlocked(now_ts)
            return len(expired_demos), removed_lockouts

    def clear(self) -> None:
        """Clear all stored Demo visitor and lockout entries."""
        with self._lock:
            self._demo_states.clear()
            self._lockout_states.clear()

    def _prune_lockouts_unlocked(self, now_ts: float) -> int:
        expired: list[str] = []
        for ip, (last_seen, state) in self._lockout_states.items():
            locked_until = state.get(_LOCKED_UNTIL_KEY)
            if isinstance(locked_until, (int, float)) and locked_until > now_ts:
                continue
            if (now_ts - last_seen) > self._lockout_ttl_seconds:
                expired.append(ip)
        for ip in expired:
            self._lockout_states.pop(ip, None)
        return len(expired)

    def _evict_oldest_lockout_unlocked(self, now_ts: float) -> None:
        # Prefer evicting oldest entries that are not currently actively locked out
        candidates = sorted(
            self._lockout_states.items(),
            key=lambda item: (
                isinstance(item[1][1].get(_LOCKED_UNTIL_KEY), (int, float))
                and float(item[1][1][_LOCKED_UNTIL_KEY]) > now_ts,
                item[1][0],
            ),
        )
        if candidates:
            self._lockout_states.pop(candidates[0][0], None)


default_session_store = VisitorSessionStore()
