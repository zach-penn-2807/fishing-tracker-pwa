"""Headless unit tests for Dev Tools Demo Mode showcase, Live guards, and Owner Access."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.database.demo_sandbox import DEMO_DB_PATH_STATE_KEY, provision_demo_sandbox
from src.services.app_service import (
    OWNER_UNLOCKED_STATE_KEY,
    TEST_MODE_STATE_KEY,
    can_mutate_sandbox_data,
    can_switch_environment,
    clear_environment_transient_state,
    format_storage_status,
    handle_owner_lock,
    handle_owner_unlock_submit,
)
from src.utils.auth import hash_passphrase, verify_owner_token


def test_format_storage_status_hides_turso_and_paths_in_demo_mode(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    demo_db = tmp_path / "demo_sessions" / "demo_abc123.db"
    env = {
        "TURSO_DATABASE_URL": "libsql://secret-prod-db.turso.io",
        "TURSO_AUTH_TOKEN": "super-secret-jwt",
    }

    demo_label = format_storage_status(
        demo_db,
        live_db_path=live_db,
        environ=env,
        allow_dotenv=False,
        is_demo_mode=True,
    )
    assert demo_label == "Isolated Demo Sandbox (Ephemeral SQLite)"
    assert "secret-prod-db.turso.io" not in demo_label
    assert "super-secret-jwt" not in demo_label
    assert "demo_abc123.db" not in demo_label


def test_environment_and_destructive_sandbox_gates() -> None:
    # Environment switching disabled in Demo, enabled when unlocked/local
    assert can_switch_environment(is_demo_mode=True) is False
    assert can_switch_environment(is_demo_mode=False) is True

    # Destructive Seed/Clear locked out of Live Mode, allowed in Test and Demo sandboxes
    assert can_mutate_sandbox_data(is_test_mode=False, is_demo_mode=False) is False
    assert can_mutate_sandbox_data(is_test_mode=True, is_demo_mode=False) is True
    assert can_mutate_sandbox_data(is_test_mode=False, is_demo_mode=True) is True


def test_clear_environment_transient_state_preserves_owner_unlock_flag() -> None:
    state: dict[str, object] = {
        TEST_MODE_STATE_KEY: True,
        OWNER_UNLOCKED_STATE_KEY: True,
        "transfer_working_payload": {"sessions": []},
        "pending_catch_mismatch": {"catch_id": 5},
        "anom_0_test": "val",
    }

    removed = clear_environment_transient_state(state)
    assert removed == ["anom_0_test", "pending_catch_mismatch", "transfer_working_payload"]
    assert state[TEST_MODE_STATE_KEY] is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is True


def test_handle_owner_unlock_submit_releases_sandbox_queues_cookie_and_locks_cleanly(
    tmp_path: Path,
) -> None:
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    stored_hash = hash_passphrase("owner-passphrase-2026", iterations=1000)
    now = datetime(2026, 12, 9, 17, 0, 0, tzinfo=UTC)

    state: dict[str, object] = {
        "transfer_working_payload": {"sessions": []},
    }
    demo_db = provision_demo_sandbox(
        state,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=7,
        now=now,
    )
    assert demo_db.exists()

    cookie_events: list[tuple[str, str | None]] = []

    # Wrong passphrase fails without unlocking or deleting sandbox
    bad = handle_owner_unlock_submit(
        "wrong-pass",
        stored_hash,
        state,
        demo_dir=demo_dir,
        now=now,
        on_cookie_set=lambda token: cookie_events.append(("set", token)),
    )
    assert bad.success is False
    assert state.get(OWNER_UNLOCKED_STATE_KEY) is not True
    assert demo_db.exists()
    assert cookie_events == []

    # Correct passphrase unlocks Live Mode, deletes demo sandbox, clears transient state, invokes cookie callback
    good = handle_owner_unlock_submit(
        "owner-passphrase-2026",
        stored_hash,
        state,
        demo_dir=demo_dir,
        now=now + timedelta(seconds=5),
        on_cookie_set=lambda token: cookie_events.append(("set", token)),
    )
    assert good.success is True
    assert good.token is not None
    assert verify_owner_token(good.token, stored_hash, now=now + timedelta(seconds=10)) is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is True
    assert state[TEST_MODE_STATE_KEY] is False
    assert DEMO_DB_PATH_STATE_KEY not in state
    assert not demo_db.exists()
    assert "transfer_working_payload" not in state
    assert cookie_events == [("set", good.token)]

    # Locking clears unlock flag and invokes cookie clear callback
    state[TEST_MODE_STATE_KEY] = True
    handle_owner_lock(
        state,
        on_cookie_clear=lambda: cookie_events.append(("clear", None)),
    )
    assert state[OWNER_UNLOCKED_STATE_KEY] is False
    assert state[TEST_MODE_STATE_KEY] is False
    assert cookie_events[-1] == ("clear", None)