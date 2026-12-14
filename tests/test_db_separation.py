"""Headless unit tests verifying Live vs. Test SQLite database isolation and safe clearing."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.database.db import (
    clear_test_database,
    get_active_session,
    get_all_sessions,
    init_db,
    log_catch,
    query_catches,
    start_session,
)
from src.database.env import is_database_empty


def test_live_and_test_databases_remain_strictly_isolated(tmp_path: Path) -> None:
    live_db = tmp_path / "live.db"
    test_db = tmp_path / "test.db"
    init_db(live_db)
    init_db(test_db)

    live_sid = start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=live_db)
    log_catch(
        session_id=live_sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11340,
        caught_at="2026-12-14T20:00",
        db_path=live_db,
    )

    assert len(get_all_sessions(db_path=live_db)) == 1
    assert len(query_catches(db_path=live_db)) == 1
    assert get_active_session(db_path=live_db) is not None

    assert get_all_sessions(db_path=test_db) == []
    assert query_catches(db_path=test_db) == []
    assert get_active_session(db_path=test_db) is None
    assert is_database_empty(test_db) is True


def test_clear_test_database_wipes_only_test_db_and_preserves_live_db(tmp_path: Path) -> None:
    live_db = tmp_path / "live.db"
    test_db = tmp_path / "test.db"
    init_db(live_db)
    init_db(test_db)

    live_sid = start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=live_db)
    log_catch(
        session_id=live_sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=12000,
        caught_at="2026-12-14T20:00",
        db_path=live_db,
    )

    test_sid = start_session("Demo Lake", "Stumps", start_time="2026-12-14T19:00", db_path=test_db)
    log_catch(
        session_id=test_sid,
        lake_name="Demo Lake",
        swim_name="Stumps",
        carp_type="Common",
        rod="Right",
        weight_grams=9500,
        caught_at="2026-12-14T21:00",
        db_path=test_db,
    )

    clear_test_database(db_path=test_db, live_db_path=live_db)

    assert is_database_empty(test_db) is True
    assert len(get_all_sessions(db_path=live_db)) == 1
    assert len(query_catches(db_path=live_db)) == 1


def test_clear_test_database_refuses_to_touch_live_db(tmp_path: Path) -> None:
    live_db = tmp_path / "live.db"
    init_db(live_db)
    start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=live_db)

    with pytest.raises(Exception):
        clear_test_database(db_path=live_db, live_db_path=live_db)

    assert len(get_all_sessions(db_path=live_db)) == 1