"""Pure authentication, passphrase hashing, lockout, and signed owner-token utilities."""

from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.utils.env_loader import DEFAULT_ENV_FILE, get_env_values

PUBLIC_DEMO_ENV = "APP_PUBLIC_DEMO"
REQUIRE_OWNER_AUTH_ENV = "APP_REQUIRE_OWNER_AUTH"
LIVE_ACCESS_PIN_HASH_ENV = "LIVE_ACCESS_PIN_HASH"

OWNER_TOKEN_COOKIE_NAME = "fishing_owner_token"
DEFAULT_TOKEN_TTL_SECONDS = 90 * 24 * 60 * 60  # 90 days
DEFAULT_MAX_FAILED_ATTEMPTS = 3
DEFAULT_LOCKOUT_SECONDS = 60
DEFAULT_LOCKOUT_LADDER_SECONDS: tuple[int, ...] = (60, 300, 1800, 7200)
DEFAULT_LOCKOUT_ESCALATION_RESET_SECONDS = 7200  # 2 hours quiet period

HASH_FORMAT_PREFIX = "pbkdf2_sha256"
PBKDF2_ALGORITHM = "sha256"
PBKDF2_ITERATIONS = 310_000
SALT_BYTES = 16
TOKEN_VERSION = "v1"

_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_FAILED_ATTEMPTS_KEY = "auth_failed_attempts"
_LOCKED_UNTIL_KEY = "auth_locked_until_ts"
_LOCKOUT_LEVEL_KEY = "auth_lockout_level"
_LAST_LOCKOUT_END_KEY = "auth_last_lockout_end_ts"


@dataclass(frozen=True)
class AuthConfig:
    """Resolved public-demo, private-lock, and owner-unlock configuration."""

    public_demo_enabled: bool
    pin_hash: str | None
    require_owner_auth: bool = False

    @property
    def owner_unlock_configured(self) -> bool:
        """Return True when a syntactically valid passphrase hash is configured."""
        return is_valid_pin_hash_format(self.pin_hash)


@dataclass(frozen=True)
class LockoutStatus:
    """Snapshot of the failed-attempt lockout state for the current session."""

    is_locked: bool
    failed_attempts: int
    remaining_seconds: int


@dataclass(frozen=True)
class UnlockResult:
    """Outcome of an owner passphrase unlock attempt."""

    success: bool
    token: str | None
    lockout: LockoutStatus
    message: str


def _now_unix(now: datetime | None = None) -> float:
    """Return the current UTC Unix timestamp as a float."""
    current = datetime.now(UTC) if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.timestamp()


def load_auth_config(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> AuthConfig:
    """Load public-demo, private-lock, and owner passphrase hash from environment or local .env.

    Automatically suppresses .env loading during pytest runs unless allow_dotenv=True.
    """
    values = get_env_values(
        (PUBLIC_DEMO_ENV, LIVE_ACCESS_PIN_HASH_ENV, REQUIRE_OWNER_AUTH_ENV),
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    raw_public_demo = values[PUBLIC_DEMO_ENV]
    raw_pin_hash = values[LIVE_ACCESS_PIN_HASH_ENV]
    raw_require_owner_auth = values[REQUIRE_OWNER_AUTH_ENV]

    public_demo_enabled = raw_public_demo.lower() in _TRUTHY_VALUES
    require_owner_auth = raw_require_owner_auth.lower() in _TRUTHY_VALUES
    pin_hash = raw_pin_hash or None
    return AuthConfig(
        public_demo_enabled=public_demo_enabled,
        pin_hash=pin_hash,
        require_owner_auth=require_owner_auth,
    )


def _parse_pin_hash(stored_hash: str | None) -> tuple[int, bytes, str] | None:
    """Parse a stored PBKDF2 hash string into (iterations, salt_bytes, digest_hex)."""
    if not stored_hash or not isinstance(stored_hash, str):
        return None

    parts = stored_hash.strip().split("$")
    if len(parts) != 4:
        return None

    prefix, iter_str, salt_hex, digest_hex = parts
    if prefix != HASH_FORMAT_PREFIX:
        return None

    try:
        iterations = int(iter_str)
    except ValueError:
        return None

    if iterations <= 0 or not salt_hex or not digest_hex:
        return None

    try:
        salt_bytes = bytes.fromhex(salt_hex)
        bytes.fromhex(digest_hex)
    except ValueError:
        return None

    return iterations, salt_bytes, digest_hex.lower()


def is_valid_pin_hash_format(stored_hash: str | None) -> bool:
    """Return True if stored_hash follows the canonical pbkdf2_sha256$<iters>$<salt>$<digest> format."""
    return _parse_pin_hash(stored_hash) is not None


def hash_passphrase(
    passphrase: str,
    *,
    salt_hex: str | None = None,
    iterations: int = PBKDF2_ITERATIONS,
) -> str:
    """Hash a plaintext owner passphrase with PBKDF2-HMAC-SHA256 and a random salt."""
    if not isinstance(passphrase, str) or not passphrase.strip():
        raise ValueError("Passphrase must be a non-empty string.")
    if iterations <= 0:
        raise ValueError("Iterations must be a positive integer.")

    resolved_salt_hex = (
        secrets.token_hex(SALT_BYTES) if salt_hex is None else salt_hex.strip().lower()
    )
    salt_bytes = bytes.fromhex(resolved_salt_hex)
    digest_hex = hashlib.pbkdf2_hmac(
        PBKDF2_ALGORITHM,
        passphrase.encode("utf-8"),
        salt_bytes,
        iterations,
    ).hex()
    return f"{HASH_FORMAT_PREFIX}${iterations}${resolved_salt_hex}${digest_hex}"


def verify_passphrase(candidate: str, stored_hash: str | None) -> bool:
    """Verify a candidate passphrase against a stored PBKDF2 hash in constant time."""
    if not isinstance(candidate, str) or not candidate:
        return False

    parsed = _parse_pin_hash(stored_hash)
    if parsed is None:
        return False

    iterations, salt_bytes, expected_digest_hex = parsed
    computed_digest_hex = hashlib.pbkdf2_hmac(
        PBKDF2_ALGORITHM,
        candidate.encode("utf-8"),
        salt_bytes,
        iterations,
    ).hex()
    return hmac.compare_digest(computed_digest_hex, expected_digest_hex)


def derive_token_signing_key(stored_hash: str) -> bytes:
    """Derive a deterministic 32-byte HMAC signing key from the stored passphrase hash.

    Rotating LIVE_ACCESS_PIN_HASH automatically changes this key, revoking old tokens.
    """
    if not is_valid_pin_hash_format(stored_hash):
        raise ValueError("Cannot derive token signing key from an invalid passphrase hash.")
    material = f"dad-fishing-pwa-owner-token-{TOKEN_VERSION}:{stored_hash.strip()}".encode()
    return hashlib.sha256(material).digest()


def create_owner_token(
    stored_hash: str,
    *,
    ttl_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
    now: datetime | None = None,
) -> str:
    """Create an HMAC-signed, expiring owner unlock token for persistent browser storage."""
    if ttl_seconds <= 0:
        raise ValueError("Token TTL must be a positive integer.")

    signing_key = derive_token_signing_key(stored_hash)
    expires_at = int(_now_unix(now)) + int(ttl_seconds)
    nonce = secrets.token_hex(12)
    payload = f"{TOKEN_VERSION}.{expires_at}.{nonce}"
    signature = hmac.new(signing_key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_owner_token(
    token: str | None,
    stored_hash: str | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Verify an HMAC-signed owner unlock token's format, signature, and expiration."""
    if not token or not isinstance(token, str) or not is_valid_pin_hash_format(stored_hash):
        return False

    parts = token.strip().split(".")
    if len(parts) != 4:
        return False

    version, expires_str, nonce, provided_sig = parts
    if version != TOKEN_VERSION or not nonce or not provided_sig:
        return False

    try:
        expires_at = int(expires_str)
    except ValueError:
        return False

    if _now_unix(now) >= expires_at:
        return False

    assert stored_hash is not None
    signing_key = derive_token_signing_key(stored_hash)
    payload = f"{version}.{expires_at}.{nonce}"
    expected_sig = hmac.new(signing_key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_sig, provided_sig.lower())


def get_lockout_status(
    session_state: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> LockoutStatus:
    """Inspect session state and return whether owner unlock is currently locked out."""
    now_ts = _now_unix(now)
    locked_until = session_state.get(_LOCKED_UNTIL_KEY)
    failed_attempts = int(session_state.get(_FAILED_ATTEMPTS_KEY, 0) or 0)

    if isinstance(locked_until, (int, float)) and locked_until > now_ts:
        remaining = max(1, math.ceil(locked_until - now_ts))
        return LockoutStatus(
            is_locked=True,
            failed_attempts=failed_attempts,
            remaining_seconds=remaining,
        )

    if isinstance(locked_until, (int, float)) and locked_until <= now_ts:
        return LockoutStatus(is_locked=False, failed_attempts=0, remaining_seconds=0)

    return LockoutStatus(
        is_locked=False,
        failed_attempts=failed_attempts,
        remaining_seconds=0,
    )


def _resolve_lockout_ladder(
    lockout_seconds: int,
    lockout_ladder: tuple[int, ...] | None,
) -> tuple[int, ...]:
    """Resolve the escalating lockout durations (60s -> 300s -> 1800s -> 7200s by default)."""
    if lockout_ladder is not None:
        cleaned = tuple(max(1, int(step)) for step in lockout_ladder)
        if cleaned:
            return cleaned
    base = max(1, int(lockout_seconds))
    if base == DEFAULT_LOCKOUT_SECONDS:
        return DEFAULT_LOCKOUT_LADDER_SECONDS
    return (base, base * 5, base * 30, base * 120)


def record_failed_attempt(
    session_state: MutableMapping[str, Any],
    *,
    max_attempts: int = DEFAULT_MAX_FAILED_ATTEMPTS,
    lockout_seconds: int = DEFAULT_LOCKOUT_SECONDS,
    lockout_ladder: tuple[int, ...] | None = None,
    escalation_reset_seconds: int = DEFAULT_LOCKOUT_ESCALATION_RESET_SECONDS,
    now: datetime | None = None,
) -> LockoutStatus:
    """Record a failed passphrase attempt and trigger an escalating cooldown once max_attempts is reached."""
    now_ts = _now_unix(now)
    current = get_lockout_status(session_state, now=now)
    if current.is_locked:
        return current

    # Clear expired lockout window before counting this new failure
    if _LOCKED_UNTIL_KEY in session_state:
        expired_until = session_state.pop(_LOCKED_UNTIL_KEY, None)
        if isinstance(expired_until, (int, float)):
            session_state[_LAST_LOCKOUT_END_KEY] = float(expired_until)
        session_state[_FAILED_ATTEMPTS_KEY] = 0

    # Cool escalation back down to level 0 after a quiet period past the last lockout
    last_lockout_end = session_state.get(_LAST_LOCKOUT_END_KEY)
    if (
        isinstance(last_lockout_end, (int, float))
        and escalation_reset_seconds >= 0
        and (now_ts - last_lockout_end) >= escalation_reset_seconds
    ):
        session_state.pop(_LOCKOUT_LEVEL_KEY, None)
        session_state.pop(_LAST_LOCKOUT_END_KEY, None)

    attempts = int(session_state.get(_FAILED_ATTEMPTS_KEY, 0) or 0) + 1
    session_state[_FAILED_ATTEMPTS_KEY] = attempts

    if attempts >= max_attempts:
        ladder = _resolve_lockout_ladder(lockout_seconds, lockout_ladder)
        level = max(0, int(session_state.get(_LOCKOUT_LEVEL_KEY, 0) or 0))
        duration = ladder[min(level, len(ladder) - 1)]
        lockout_end = now_ts + duration
        session_state[_LOCKED_UNTIL_KEY] = lockout_end
        session_state[_LOCKOUT_LEVEL_KEY] = min(level + 1, len(ladder) - 1)
        session_state[_LAST_LOCKOUT_END_KEY] = lockout_end
        return LockoutStatus(
            is_locked=True,
            failed_attempts=attempts,
            remaining_seconds=duration,
        )

    return LockoutStatus(
        is_locked=False,
        failed_attempts=attempts,
        remaining_seconds=0,
    )


def reset_lockout_state(session_state: MutableMapping[str, Any]) -> None:
    """Clear failed-attempt counters, lockout timestamps, and escalation level from session state."""
    session_state.pop(_FAILED_ATTEMPTS_KEY, None)
    session_state.pop(_LOCKED_UNTIL_KEY, None)
    session_state.pop(_LOCKOUT_LEVEL_KEY, None)
    session_state.pop(_LAST_LOCKOUT_END_KEY, None)


def attempt_owner_unlock(
    candidate: str,
    stored_hash: str | None,
    session_state: MutableMapping[str, Any],
    *,
    max_attempts: int = DEFAULT_MAX_FAILED_ATTEMPTS,
    lockout_seconds: int = DEFAULT_LOCKOUT_SECONDS,
    lockout_ladder: tuple[int, ...] | None = None,
    escalation_reset_seconds: int = DEFAULT_LOCKOUT_ESCALATION_RESET_SECONDS,
    ttl_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
    now: datetime | None = None,
) -> UnlockResult:
    """Validate an owner passphrase attempt with escalating lockout enforcement and token issuance."""
    if not is_valid_pin_hash_format(stored_hash):
        return UnlockResult(
            success=False,
            token=None,
            lockout=get_lockout_status(session_state, now=now),
            message="Owner Live Mode unlock is not configured on this server.",
        )

    status = get_lockout_status(session_state, now=now)
    if status.is_locked:
        return UnlockResult(
            success=False,
            token=None,
            lockout=status,
            message=f"Too many failed attempts. Try again in {status.remaining_seconds}s.",
        )

    if verify_passphrase(candidate, stored_hash):
        reset_lockout_state(session_state)
        assert stored_hash is not None
        token = create_owner_token(stored_hash, ttl_seconds=ttl_seconds, now=now)
        return UnlockResult(
            success=True,
            token=token,
            lockout=LockoutStatus(is_locked=False, failed_attempts=0, remaining_seconds=0),
            message="Live Mode unlocked.",
        )

    updated = record_failed_attempt(
        session_state,
        max_attempts=max_attempts,
        lockout_seconds=lockout_seconds,
        lockout_ladder=lockout_ladder,
        escalation_reset_seconds=escalation_reset_seconds,
        now=now,
    )
    if updated.is_locked:
        msg = f"Incorrect passphrase. Locked for {updated.remaining_seconds} seconds."
    else:
        remaining_tries = max(0, max_attempts - updated.failed_attempts)
        msg = f"Incorrect passphrase. {remaining_tries} attempt(s) remaining before lockout."
    return UnlockResult(
        success=False,
        token=None,
        lockout=updated,
        message=msg,
    )