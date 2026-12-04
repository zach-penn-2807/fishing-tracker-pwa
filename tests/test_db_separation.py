"""Unit tests for Live vs. Test SQLite database isolation and guarded clearing."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.database.db import (
    clear_test_database,
    end_session,
    get_active_session,
    get_all_sessions,
    get_known_lakes,
    init_db,
    log_catch,
    query_catches,
    start_session,
)
from src.database.env import is_database_empty


def test_live_and_test_databases_remain_isolated(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"

    init_db(live_db)
    init_db(test_db)

    # Write a session + catch to Live DB only
    live_sid = start_session(
        lake_name="Pit 2",
        starting_swim="The Point",
        start_time="2026-06-01T18:00",
        db_path=live_db,
    )
    log_catch(
        session_id=live_sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=13608,
        caught_at="2026-06-01T22:15",
        db_path=live_db,
    )

    # Write a different session to Test DB only
    test_sid = start_session(
        lake_name="Demo Lake",
        starting_swim="Willow Peg",
        start_time="2026-06-02T09:00",
        db_path=test_db,
    )
    end_session(test_sid, end_time="2026-06-02T17:00", db_path=test_db)

    assert get_known_lakes(db_path=live_db) == ["Pit 2"]
    assert get_known_lakes(db_path=test_db) == ["Demo Lake"]
    assert len(query_catches(db_path=live_db)) == 1
    assert len(query_catches(db_path=test_db)) == 0
    assert get_active_session(db_path=live_db) is not None
    assert get_active_session(db_path=test_db) is None


def test_clear_test_database_wipes_test_only_and_keeps_live_intact(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"

    init_db(live_db)
    init_db(test_db)

    start_session("Pit 2", "The Point", "2026-06-01T18:00", db_path=live_db)
    test_sid = start_session("Demo Lake", "Bay 1", "2026-06-02T08:00", db_path=test_db)
    log_catch(
        session_id=test_sid,
        lake_name="Demo Lake",
        swim_name="Bay 1",
        carp_type="Common",
        rod="Right",
        weight_grams=9500,
        caught_at="2026-06-02T11:30",
        db_path=test_db,
    )

    assert is_database_empty(test_db) is False

    clear_test_database(db_path=test_db, live_db_path=live_db)

    assert is_database_empty(test_db) is True
    assert get_all_sessions(db_path=test_db) == []
    assert len(get_all_sessions(db_path=live_db)) == 1


def test_clear_test_database_refuses_live_db(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    init_db(live_db)
    start_session("Pit 2", "The Point", "2026-06-01T18:00", db_path=live_db)

    with pytest.raises(ValueError, match="live database"):
        clear_test_database(db_path=live_db, live_db_path=live_db)

    assert len(get_all_sessions(db_path=live_db)) == 1