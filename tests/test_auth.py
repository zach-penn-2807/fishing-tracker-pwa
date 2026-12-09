"""Headless unit tests for authentication, passphrase hashing, lockout, and signed tokens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scripts.hash_pin import generate_env_line
from src.utils.auth import (
    LIVE_ACCESS_PIN_HASH_ENV,
    PUBLIC_DEMO_ENV,
    attempt_owner_unlock,
    create_owner_token,
    get_lockout_status,
    hash_passphrase,
    is_valid_pin_hash_format,
    load_auth_config,
    verify_owner_token,
    verify_passphrase,
)


def test_load_auth_config_defaults_to_live_mode_when_unset(tmp_path: Path) -> None:
    cfg = load_auth_config(environ={}, env_file=tmp_path / ".env", allow_dotenv=True)
    assert cfg.public_demo_enabled is False
    assert cfg.pin_hash is None
    assert cfg.owner_unlock_configured is False


def test_load_auth_config_reads_dotenv_and_prefers_environ(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    stored_hash = hash_passphrase("carp-secret", iterations=1000)
    env_file.write_text(
        f"{PUBLIC_DEMO_ENV}=true\n{LIVE_ACCESS_PIN_HASH_ENV}={stored_hash}\n",
        encoding="utf-8",
    )

    from_dotenv = load_auth_config(environ={}, env_file=env_file, allow_dotenv=True)
    assert from_dotenv.public_demo_enabled is True
    assert from_dotenv.pin_hash == stored_hash
    assert from_dotenv.owner_unlock_configured is True

    # os.environ overrides .env
    overridden = load_auth_config(
        environ={PUBLIC_DEMO_ENV: "false"},
        env_file=env_file,
        allow_dotenv=True,
    )
    assert overridden.public_demo_enabled is False
    assert overridden.pin_hash == stored_hash


def test_load_auth_config_suppresses_dotenv_under_pytest(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"{PUBLIC_DEMO_ENV}=true\n", encoding="utf-8")

    cfg = load_auth_config(
        environ={"PYTEST_CURRENT_TEST": "tests/test_auth.py::test_example"},
        env_file=env_file,
    )
    assert cfg.public_demo_enabled is False
    assert cfg.pin_hash is None


def test_hash_and_verify_passphrase_uses_unique_salts_and_rejects_bad_inputs() -> None:
    h1 = hash_passphrase("pit2-night-bite", iterations=1000)
    h2 = hash_passphrase("pit2-night-bite", iterations=1000)

    assert h1 != h2  # Random salt per hash
    assert is_valid_pin_hash_format(h1) is True
    assert verify_passphrase("pit2-night-bite", h1) is True
    assert verify_passphrase("wrong-passphrase", h1) is False
    assert verify_passphrase("", h1) is False
    assert verify_passphrase("pit2-night-bite", None) is False
    assert verify_passphrase("pit2-night-bite", "not-a-valid-hash") is False

    with pytest.raises(ValueError, match="non-empty"):
        hash_passphrase("   ")


def test_owner_token_validates_expires_and_revokes_on_passphrase_rotation() -> None:
    base_time = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)
    hash_v1 = hash_passphrase("original-passphrase", iterations=1000)
    hash_v2 = hash_passphrase("rotated-passphrase", iterations=1000)

    token = create_owner_token(hash_v1, ttl_seconds=3600, now=base_time)

    # Valid before expiry
    assert verify_owner_token(token, hash_v1, now=base_time + timedelta(minutes=30)) is True

    # Tampered signature fails
    tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
    assert verify_owner_token(tampered, hash_v1, now=base_time + timedelta(minutes=1)) is False

    # Expired token fails
    assert verify_owner_token(token, hash_v1, now=base_time + timedelta(seconds=3601)) is False

    # Rotating LIVE_ACCESS_PIN_HASH automatically invalidates old tokens
    assert verify_owner_token(token, hash_v2, now=base_time + timedelta(minutes=1)) is False


def test_lockout_triggers_after_three_failures_and_clears_after_60_seconds() -> None:
    stored_hash = hash_passphrase("mirror-30lb", iterations=1000)
    state: dict[str, object] = {}
    t0 = datetime(2026, 12, 9, 14, 0, 0, tzinfo=UTC)

    # 1st failure
    r1 = attempt_owner_unlock("bad1", stored_hash, state, now=t0)
    assert r1.success is False
    assert r1.lockout.is_locked is False
    assert r1.lockout.failed_attempts == 1

    # 2nd failure
    r2 = attempt_owner_unlock("bad2", stored_hash, state, now=t0 + timedelta(seconds=5))
    assert r2.success is False
    assert r2.lockout.is_locked is False
    assert r2.lockout.failed_attempts == 2

    # 3rd failure -> locked for 60 seconds
    r3 = attempt_owner_unlock("bad3", stored_hash, state, now=t0 + timedelta(seconds=10))
    assert r3.success is False
    assert r3.lockout.is_locked is True
    assert r3.lockout.remaining_seconds == 60

    # Even the correct passphrase is rejected while locked
    blocked = attempt_owner_unlock(
        "mirror-30lb",
        stored_hash,
        state,
        now=t0 + timedelta(seconds=40),
    )
    assert blocked.success is False
    assert blocked.token is None
    assert blocked.lockout.is_locked is True
    assert blocked.lockout.remaining_seconds == 30

    # After 60 seconds, lockout expires and valid passphrase succeeds
    unlocked = attempt_owner_unlock(
        "mirror-30lb",
        stored_hash,
        state,
        now=t0 + timedelta(seconds=71),
    )
    assert unlocked.success is True
    assert unlocked.token is not None
    assert verify_owner_token(unlocked.token, stored_hash, now=t0 + timedelta(seconds=72)) is True
    assert get_lockout_status(state, now=t0 + timedelta(seconds=72)).failed_attempts == 0


def test_attempt_owner_unlock_fails_safely_when_hash_unconfigured() -> None:
    state: dict[str, object] = {}
    res = attempt_owner_unlock("anything", None, state)
    assert res.success is False
    assert res.token is None
    assert "not configured" in res.message.lower()


def test_hash_pin_script_generates_valid_env_line() -> None:
    line = generate_env_line("bankside-passphrase-2026")
    assert line.startswith(f"{LIVE_ACCESS_PIN_HASH_ENV}=pbkdf2_sha256$")
    _, stored_hash = line.split("=", 1)
    assert verify_passphrase("bankside-passphrase-2026", stored_hash) is True