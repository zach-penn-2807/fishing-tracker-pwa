"""Thread-safe stateless HTTP visitor store and signed Demo cookie helpers."""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
import threading
from collections import deque
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.demo_sandbox import (
    DEFAULT_MAX_AGE_SECONDS,
    DEMO_DB_PREFIX,
    DEMO_DB_SUFFIX,
)
from src.utils.auth import (
    DEFAULT_LOCKOUT_ESCALATION_RESET_SECONDS,
    is_valid_pin_hash_format,
)

DEMO_SESSION_COOKIE_NAME = "fishing_demo_sid"
ENV_MODE_COOKIE_NAME = "fishing_env_mode"
DEMO_TOKEN_VERSION = "d1"

DEFAULT_DEMO_COOKIE_TTL_SECONDS = DEFAULT_MAX_AGE_SECONDS  # 60 minutes sliding idle TTL
DEFAULT_LOCKOUT_TTL_SECONDS = DEFAULT_LOCKOUT_ESCALATION_RESET_SECONDS  # 2 hours escalation retention
MAX_LOCKOUT_BUCKETS = 2048

DEFAULT_GLOBAL_UNLOCK_MAX_FAILURES = 15
DEFAULT_GLOBAL_UNLOCK_WINDOW_SECONDS = 15 * 60  # 15 minutes
DEFAULT_DEMO_NLQ_IP_LIMIT = 6
DEFAULT_DEMO_NLQ_GLOBAL_LIMIT = 50
DEFAULT_DEMO_NLQ_WINDOW_SECONDS = 60 * 60  # 1 hour
DEFAULT_DEMO_PROVISION_IP_LIMIT = 5
DEFAULT_DEMO_PROVISION_WINDOW_SECONDS = 10 * 60  # 10 minutes
DEFAULT_DEMO_TELEMETRY_IP_LIMIT = 60
DEFAULT_DEMO_TELEMETRY_WINDOW_SECONDS = 10 * 60  # 10 minutes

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


def _prune_window_deque(
    entries: deque[float],
    *,
    now_ts: float,
    window_seconds: int,
) -> None:
    """Drop timestamps outside the active sliding window."""
    cutoff = now_ts - window_seconds
    while entries and entries[0] <= cutoff:
        entries.popleft()


def _check_window_capacity(
    entries: deque[float],
    *,
    now_ts: float,
    limit: int,
    window_seconds: int,
) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds) for a sliding-window timestamp deque."""
    _prune_window_deque(entries, now_ts=now_ts, window_seconds=window_seconds)
    if len(entries) >= limit:
        retry_after = max(1, math.ceil((entries[0] + window_seconds) - now_ts))
        return False, retry_after
    return True, 0


class VisitorSessionStore:
    """Thread-safe, TTL-pruned in-process store for Demo visitor state, IP lockouts, and rate limits."""

    def __init__(
        self,
        *,
        demo_ttl_seconds: int = DEFAULT_DEMO_COOKIE_TTL_SECONDS,
        lockout_ttl_seconds: int = DEFAULT_LOCKOUT_TTL_SECONDS,
        max_lockout_buckets: int = MAX_LOCKOUT_BUCKETS,
        fallback_signing_key: bytes | None = None,
        global_unlock_max_failures: int = DEFAULT_GLOBAL_UNLOCK_MAX_FAILURES,
        global_unlock_window_seconds: int = DEFAULT_GLOBAL_UNLOCK_WINDOW_SECONDS,
        demo_nlq_ip_limit: int = DEFAULT_DEMO_NLQ_IP_LIMIT,
        demo_nlq_global_limit: int = DEFAULT_DEMO_NLQ_GLOBAL_LIMIT,
        demo_nlq_window_seconds: int = DEFAULT_DEMO_NLQ_WINDOW_SECONDS,
        demo_provision_ip_limit: int = DEFAULT_DEMO_PROVISION_IP_LIMIT,
        demo_provision_window_seconds: int = DEFAULT_DEMO_PROVISION_WINDOW_SECONDS,
        demo_telemetry_ip_limit: int = DEFAULT_DEMO_TELEMETRY_IP_LIMIT,
        demo_telemetry_window_seconds: int = DEFAULT_DEMO_TELEMETRY_WINDOW_SECONDS,
    ) -> None:
        self._lock = threading.RLock()
        self._demo_ttl_seconds = max(1, int(demo_ttl_seconds))
        self._lockout_ttl_seconds = max(1, int(lockout_ttl_seconds))
        self._max_lockout_buckets = max(1, int(max_lockout_buckets))
        self._fallback_signing_key = (
            fallback_signing_key if fallback_signing_key is not None else secrets.token_bytes(32)
        )
        self._global_unlock_max_failures = max(1, int(global_unlock_max_failures))
        self._global_unlock_window_seconds = max(1, int(global_unlock_window_seconds))
        self._demo_nlq_ip_limit = max(1, int(demo_nlq_ip_limit))
        self._demo_nlq_global_limit = max(1, int(demo_nlq_global_limit))
        self._demo_nlq_window_seconds = max(1, int(demo_nlq_window_seconds))
        self._demo_provision_ip_limit = max(1, int(demo_provision_ip_limit))
        self._demo_provision_window_seconds = max(1, int(demo_provision_window_seconds))
        self._demo_telemetry_ip_limit = max(1, int(demo_telemetry_ip_limit))
        self._demo_telemetry_window_seconds = max(1, int(demo_telemetry_window_seconds))

        self._demo_states: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lockout_states: dict[str, tuple[float, dict[str, Any]]] = {}
        self._global_unlock_failures: deque[float] = deque()
        self._global_unlock_alerted_until_ts: float = 0.0
        self._demo_nlq_global_calls: deque[float] = deque()
        self._demo_nlq_ip_calls: dict[str, deque[float]] = {}
        self._demo_provision_ip_calls: dict[str, deque[float]] = {}
        self._demo_telemetry_ip_calls: dict[str, deque[float]] = {}

    @property
    def global_unlock_max_failures(self) -> int:
        """Return the container-wide failed-unlock threshold."""
        return self._global_unlock_max_failures

    @property
    def global_unlock_window_seconds(self) -> int:
        """Return the container-wide failed-unlock sliding window in seconds."""
        return self._global_unlock_window_seconds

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

    def check_global_unlock_throttle(
        self,
        *,
        now: datetime | None = None,
    ) -> tuple[bool, int]:
        """Return ``(is_throttled, retry_after_seconds)`` for container-wide failed unlocks."""
        now_ts = _now_unix(now)
        with self._lock:
            allowed, retry_after = _check_window_capacity(
                self._global_unlock_failures,
                now_ts=now_ts,
                limit=self._global_unlock_max_failures,
                window_seconds=self._global_unlock_window_seconds,
            )
            return (not allowed), retry_after

    def record_global_unlock_failure(
        self,
        *,
        now: datetime | None = None,
    ) -> tuple[bool, int, bool]:
        """Record a container-wide failed unlock attempt.

        Returns ``(is_throttled, retry_after_seconds, newly_triggered_alert)`` so callers
        can emit at most one high-priority notification per throttle window.
        """
        now_ts = _now_unix(now)
        with self._lock:
            _prune_window_deque(
                self._global_unlock_failures,
                now_ts=now_ts,
                window_seconds=self._global_unlock_window_seconds,
            )
            self._global_unlock_failures.append(now_ts)
            if len(self._global_unlock_failures) >= self._global_unlock_max_failures:
                window_end = self._global_unlock_failures[0] + self._global_unlock_window_seconds
                retry_after = max(1, math.ceil(window_end - now_ts))
                newly_triggered = now_ts >= self._global_unlock_alerted_until_ts
                if newly_triggered:
                    self._global_unlock_alerted_until_ts = window_end
                return True, retry_after, newly_triggered
            return False, 0, False

    def check_demo_nlq_budget(
        self,
        client_ip: str,
        *,
        now: datetime | None = None,
    ) -> tuple[bool, int, str]:
        """Check per-IP and container-wide Demo live AI budgets without spending a slot.

        Returns ``(allowed, retry_after_seconds, limit_scope)`` where ``limit_scope`` is
        ``""``, ``"ip"``, or ``"global"``.
        """
        now_ts = _now_unix(now)
        bucket_key = client_ip.strip() or "unknown"
        with self._lock:
            ip_entries = self._demo_nlq_ip_calls.get(bucket_key)
            if ip_entries is not None:
                ip_allowed, ip_retry = _check_window_capacity(
                    ip_entries,
                    now_ts=now_ts,
                    limit=self._demo_nlq_ip_limit,
                    window_seconds=self._demo_nlq_window_seconds,
                )
                if not ip_entries:
                    self._demo_nlq_ip_calls.pop(bucket_key, None)
                if not ip_allowed:
                    return False, ip_retry, "ip"

            global_allowed, global_retry = _check_window_capacity(
                self._demo_nlq_global_calls,
                now_ts=now_ts,
                limit=self._demo_nlq_global_limit,
                window_seconds=self._demo_nlq_window_seconds,
            )
            if not global_allowed:
                return False, global_retry, "global"

            return True, 0, ""

    def record_demo_nlq_call(
        self,
        client_ip: str,
        *,
        now: datetime | None = None,
    ) -> None:
        """Charge one live uncached Demo AI call against the caller IP and container-wide window."""
        now_ts = _now_unix(now)
        bucket_key = client_ip.strip() or "unknown"
        with self._lock:
            _prune_window_deque(
                self._demo_nlq_global_calls,
                now_ts=now_ts,
                window_seconds=self._demo_nlq_window_seconds,
            )
            self._demo_nlq_global_calls.append(now_ts)

            ip_entries = self._get_or_create_window_bucket_unlocked(
                self._demo_nlq_ip_calls,
                bucket_key,
                now_ts=now_ts,
                window_seconds=self._demo_nlq_window_seconds,
            )
            ip_entries.append(now_ts)

    def consume_demo_provision_budget(
        self,
        client_ip: str,
        *,
        now: datetime | None = None,
    ) -> tuple[bool, int]:
        """Atomically check and consume one fresh Demo sandbox creation slot for ``client_ip``."""
        now_ts = _now_unix(now)
        bucket_key = client_ip.strip() or "unknown"
        with self._lock:
            ip_entries = self._get_or_create_window_bucket_unlocked(
                self._demo_provision_ip_calls,
                bucket_key,
                now_ts=now_ts,
                window_seconds=self._demo_provision_window_seconds,
            )
            allowed, retry_after = _check_window_capacity(
                ip_entries,
                now_ts=now_ts,
                limit=self._demo_provision_ip_limit,
                window_seconds=self._demo_provision_window_seconds,
            )
            if not allowed:
                return False, retry_after
            ip_entries.append(now_ts)
            return True, 0

    def consume_demo_telemetry_budget(
        self,
        client_ip: str,
        *,
        now: datetime | None = None,
    ) -> tuple[bool, int]:
        """Atomically check and consume one Demo telemetry beacon slot for ``client_ip``."""
        now_ts = _now_unix(now)
        bucket_key = client_ip.strip() or "unknown"
        with self._lock:
            ip_entries = self._get_or_create_window_bucket_unlocked(
                self._demo_telemetry_ip_calls,
                bucket_key,
                now_ts=now_ts,
                window_seconds=self._demo_telemetry_window_seconds,
            )
            allowed, retry_after = _check_window_capacity(
                ip_entries,
                now_ts=now_ts,
                limit=self._demo_telemetry_ip_limit,
                window_seconds=self._demo_telemetry_window_seconds,
            )
            if not allowed:
                return False, retry_after
            ip_entries.append(now_ts)
            return True, 0

    def prune_stale(self, *, now: datetime | None = None) -> tuple[int, int]:
        """Prune expired Demo visitor states, IP lockout buckets, and sliding-window entries."""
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
            _prune_window_deque(
                self._global_unlock_failures,
                now_ts=now_ts,
                window_seconds=self._global_unlock_window_seconds,
            )
            _prune_window_deque(
                self._demo_nlq_global_calls,
                now_ts=now_ts,
                window_seconds=self._demo_nlq_window_seconds,
            )
            self._prune_window_buckets_unlocked(
                self._demo_nlq_ip_calls,
                now_ts=now_ts,
                window_seconds=self._demo_nlq_window_seconds,
            )
            self._prune_window_buckets_unlocked(
                self._demo_provision_ip_calls,
                now_ts=now_ts,
                window_seconds=self._demo_provision_window_seconds,
            )
            self._prune_window_buckets_unlocked(
                self._demo_telemetry_ip_calls,
                now_ts=now_ts,
                window_seconds=self._demo_telemetry_window_seconds,
            )
            return len(expired_demos), removed_lockouts

    def clear(self) -> None:
        """Clear all stored Demo visitor, lockout, and rate-limit entries."""
        with self._lock:
            self._demo_states.clear()
            self._lockout_states.clear()
            self._global_unlock_failures.clear()
            self._global_unlock_alerted_until_ts = 0.0
            self._demo_nlq_global_calls.clear()
            self._demo_nlq_ip_calls.clear()
            self._demo_provision_ip_calls.clear()
            self._demo_telemetry_ip_calls.clear()

    def _prune_window_buckets_unlocked(
        self,
        buckets: dict[str, deque[float]],
        *,
        now_ts: float,
        window_seconds: int,
    ) -> None:
        empty_keys: list[str] = []
        for ip, entries in buckets.items():
            _prune_window_deque(entries, now_ts=now_ts, window_seconds=window_seconds)
            if not entries:
                empty_keys.append(ip)
        for ip in empty_keys:
            buckets.pop(ip, None)

    def _get_or_create_window_bucket_unlocked(
        self,
        buckets: dict[str, deque[float]],
        bucket_key: str,
        *,
        now_ts: float,
        window_seconds: int,
    ) -> deque[float]:
        existing = buckets.get(bucket_key)
        if existing is not None:
            _prune_window_deque(existing, now_ts=now_ts, window_seconds=window_seconds)
            return existing

        self._prune_window_buckets_unlocked(
            buckets,
            now_ts=now_ts,
            window_seconds=window_seconds,
        )
        if len(buckets) >= self._max_lockout_buckets:
            oldest_key = min(
                buckets.items(),
                key=lambda item: item[1][-1] if item[1] else 0.0,
            )[0]
            buckets.pop(oldest_key, None)

        entries: deque[float] = deque()
        buckets[bucket_key] = entries
        return entries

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
