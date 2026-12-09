"""Headless unit tests for per-session Demo sandbox provisioning and cleanup."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.database.connection import is_schema_initialized, reset_schema_init_cache
from src.database.db import get_all_sessions, start_session
from src.database.demo_sandbox import (
    DEMO_DB_PATH_STATE_KEY,
    DEMO_SESSION_ID_STATE_KEY,
    build_demo_db_path,
    cleanup_demo_sandboxes,
    clear_demo_sandbox,
    provision_demo_sandbox,
    release_demo_sandbox,
    reset_demo_sandbox,
    touch_demo_sandbox,
)
from src.database.env import (
    build_backup_filename,
    get_environment_label,
    is_database_empty,
    is_demo_db_path,
)


def test_env_demo_helpers_and_path_detection(tmp_path: Path) -> None:
    demo_dir = tmp_path / "demo_sessions"
    sample_file = demo_dir / "demo_abcd1234.db"

    assert get_environment_label(False, is_demo_mode=True) == "Demo"
    assert get_environment_label(True, is_demo_mode=False) == "Test"
    assert get_environment_label(False, is_demo_mode=False) == "Live"

    ts = datetime(2026, 12, 9, 15, 30, 0, tzinfo=UTC)
    assert (
        build_backup_filename(False, now=ts, is_demo_mode=True)
        == "fishing_demo_backup_20261209_153000.json"
    )
    assert is_demo_db_path(sample_file, demo_dir=demo_dir) is True
    assert is_demo_db_path(tmp_path / "fishing.db", demo_dir=demo_dir) is False
    assert is_demo_db_path(":memory:", demo_dir=demo_dir) is False


def test_build_demo_db_path_rejects_traversal(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Invalid demo session"):
        build_demo_db_path("../fishing", demo_dir=tmp_path)


def test_provision_demo_sandbox_isolates_visitors_and_reuses_without_reseeding(
    tmp_path: Path,
) -> None:
    reset_schema_init_cache()
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"

    visitor_a: dict[str, object] = {}
    visitor_b: dict[str, object] = {}

    db_a = provision_demo_sandbox(
        visitor_a,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=2,
        rng_seed=101,
    )
    db_b = provision_demo_sandbox(
        visitor_b,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=2,
        rng_seed=202,
    )

    assert db_a != db_b
    assert db_a.exists() and db_b.exists()
    assert len(get_all_sessions(db_path=db_a)) == 2
    assert len(get_all_sessions(db_path=db_b)) == 2

    # Visitor A mutates their own sandbox; Visitor B is completely unaffected
    start_session("Visitor A Custom Lake", "Swim 1", db_path=db_a)
    assert len(get_all_sessions(db_path=db_a)) == 3
    assert len(get_all_sessions(db_path=db_b)) == 2

    # Calling provision again for Visitor A reuses db_a without wiping their new session
    db_a_again = provision_demo_sandbox(
        visitor_a,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=2,
    )
    assert db_a_again == db_a
    assert len(get_all_sessions(db_path=db_a_again)) == 3


def test_cleanup_enforces_idle_expiry_file_ceiling_and_evicts_init_cache(
    tmp_path: Path,
) -> None:
    reset_schema_init_cache()
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    t0 = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)

    created: list[Path] = []
    for idx in range(4):
        state: dict[str, object] = {}
        path = provision_demo_sandbox(
            state,
            demo_dir=demo_dir,
            live_db_path=live_db,
            max_files=10,
            session_count=1,
            rng_seed=idx,
            now=t0 + timedelta(minutes=idx * 10),
        )
        created.append(path)
        assert is_schema_initialized(path) is True

    # At t0 + 75m: created[0] (age 75m) and created[1] (age 65m) are expired (>60m)
    deleted_idle = cleanup_demo_sandboxes(
        demo_dir=demo_dir,
        max_age_seconds=3600,
        max_files=25,
        now=t0 + timedelta(minutes=75),
    )
    assert set(deleted_idle) == {created[0], created[1]}
    assert not created[0].exists()
    assert not created[1].exists()
    assert is_schema_initialized(created[0]) is False
    assert is_schema_initialized(created[1]) is False
    assert created[2].exists() and created[3].exists()

    # Now enforce a strict ceiling of 1 file -> oldest remaining (created[2]) is evicted
    touch_demo_sandbox(created[3], now=t0 + timedelta(minutes=76))
    deleted_cap = cleanup_demo_sandboxes(
        demo_dir=demo_dir,
        max_age_seconds=3600,
        max_files=1,
        now=t0 + timedelta(minutes=76),
    )
    assert deleted_cap == [created[2]]
    assert not created[2].exists()
    assert created[3].exists()


def test_reset_clear_release_and_live_db_guard(tmp_path: Path) -> None:
    reset_schema_init_cache()
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    state: dict[str, object] = {}

    demo_db = provision_demo_sandbox(
        state,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=2,
        rng_seed=5,
    )
    assert is_database_empty(demo_db, live_db_path=live_db) is False

    # Clear removes all rows
    clear_demo_sandbox(demo_db, live_db_path=live_db)
    assert is_database_empty(demo_db, live_db_path=live_db) is True

    # Reset re-seeds cleanly
    report = reset_demo_sandbox(demo_db, live_db_path=live_db, session_count=3, rng_seed=9)
    assert report.sessions_inserted == 3
    assert len(get_all_sessions(db_path=demo_db)) == 3

    # Release deletes the file and clears session_state keys
    assert release_demo_sandbox(state, demo_dir=demo_dir) is True
    assert not demo_db.exists()
    assert DEMO_DB_PATH_STATE_KEY not in state
    assert DEMO_SESSION_ID_STATE_KEY not in state

    # Live DB safety guard cannot be bypassed
    with pytest.raises(ValueError, match="Safety guard triggered"):
        reset_demo_sandbox(live_db, live_db_path=live_db)
    with pytest.raises(ValueError, match="Safety guard triggered"):
        clear_demo_sandbox(live_db, live_db_path=live_db)