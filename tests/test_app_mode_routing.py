"""Headless unit tests for top-level app.py Live/Test/Demo routing and cookie unlock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app import resolve_app_mode
from src.database.db import get_all_sessions
from src.database.env import LIVE_DB_PATH, TEST_DB_PATH, is_demo_db_path
from src.ui.dev_tools_page import (
    OWNER_UNLOCKED_STATE_KEY,
    TEST_MODE_STATE_KEY,
    handle_owner_lock,
)
from src.utils.auth import AuthConfig, create_owner_token, hash_passphrase


def test_local_mode_defaults_to_live_and_preserves_test_switching() -> None:
    cfg = AuthConfig(public_demo_enabled=False, pin_hash=None)
    state: dict[str, object] = {}

    live_mode = resolve_app_mode(state, auth_config=cfg)
    assert live_mode.public_demo_enabled is False
    assert live_mode.is_demo_mode is False
    assert live_mode.is_test_mode is False
    assert live_mode.active_db_path == LIVE_DB_PATH

    state[TEST_MODE_STATE_KEY] = True
    test_mode = resolve_app_mode(state, auth_config=cfg)
    assert test_mode.is_demo_mode is False
    assert test_mode.is_test_mode is True
    assert test_mode.active_db_path == TEST_DB_PATH


def test_public_demo_boots_unauthenticated_visitor_into_seeded_sandbox(
    tmp_path: Path,
) -> None:
    stored_hash = hash_passphrase("owner-secret", iterations=1000)
    cfg = AuthConfig(public_demo_enabled=True, pin_hash=stored_hash)
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    state: dict[str, object] = {}

    mode = resolve_app_mode(
        state,
        auth_config=cfg,
        cookie_token=None,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=2,
        rng_seed=12,
    )
    assert mode.public_demo_enabled is True
    assert mode.is_demo_mode is True
    assert mode.is_test_mode is False
    assert is_demo_db_path(mode.active_db_path, demo_dir=demo_dir) is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is False
    assert len(get_all_sessions(db_path=mode.active_db_path)) == 2


def test_public_demo_valid_cookie_unlocks_live_mode_on_first_render(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 9, 15, 0, 0, tzinfo=UTC)
    stored_hash = hash_passphrase("owner-secret", iterations=1000)
    token = create_owner_token(stored_hash, ttl_seconds=3600, now=now)
    cfg = AuthConfig(public_demo_enabled=True, pin_hash=stored_hash)
    demo_dir = tmp_path / "demo_sessions"
    state: dict[str, object] = {}

    mode = resolve_app_mode(
        state,
        auth_config=cfg,
        cookie_token=token,
        demo_dir=demo_dir,
        now=now + timedelta(minutes=10),
    )
    assert mode.public_demo_enabled is True
    assert mode.is_demo_mode is False
    assert mode.is_test_mode is False
    assert mode.active_db_path == LIVE_DB_PATH
    assert state[OWNER_UNLOCKED_STATE_KEY] is True
    # Zero demo files created when Dad loads with a valid cookie
    assert not demo_dir.exists()


def test_public_demo_rejects_expired_or_tampered_cookie(tmp_path: Path) -> None:
    now = datetime(2026, 12, 9, 15, 0, 0, tzinfo=UTC)
    stored_hash = hash_passphrase("owner-secret", iterations=1000)
    expired_token = create_owner_token(stored_hash, ttl_seconds=60, now=now)
    cfg = AuthConfig(public_demo_enabled=True, pin_hash=stored_hash)
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    state: dict[str, object] = {}

    mode = resolve_app_mode(
        state,
        auth_config=cfg,
        cookie_token=expired_token,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=3,
        now=now + timedelta(minutes=5),
    )
    assert mode.is_demo_mode is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is False


def test_public_demo_fails_safe_into_demo_when_pin_hash_unconfigured(
    tmp_path: Path,
) -> None:
    cfg = AuthConfig(public_demo_enabled=True, pin_hash=None)
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    state: dict[str, object] = {OWNER_UNLOCKED_STATE_KEY: True}

    mode = resolve_app_mode(
        state,
        auth_config=cfg,
        cookie_token="v1.9999999999.abc.def",
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=4,
    )
    assert mode.is_demo_mode is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is False


def test_explicit_owner_lock_does_not_reunlock_from_stale_cookie(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 9, 15, 0, 0, tzinfo=UTC)
    stored_hash = hash_passphrase("owner-secret", iterations=1000)
    valid_cookie = create_owner_token(stored_hash, ttl_seconds=3600, now=now)
    cfg = AuthConfig(public_demo_enabled=True, pin_hash=stored_hash)
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"

    state: dict[str, object] = {OWNER_UNLOCKED_STATE_KEY: True}
    handle_owner_lock(state)

    # Immediate rerun still sees the old cookie in st.context.cookies before JS clears it
    mode = resolve_app_mode(
        state,
        auth_config=cfg,
        cookie_token=valid_cookie,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=9,
        now=now + timedelta(seconds=5),
    )
    assert mode.is_demo_mode is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is False