"""Unit tests for Live vs. Test database environment resolution and safety guards."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

import pytest

from src.database.env import (
    LIVE_DB_PATH,
    TEST_DB_PATH,
    assert_not_live_db,
    build_backup_filename,
    get_environment_label,
    is_database_empty,
    resolve_db_path,
)


def _create_empty_schema(db_path: Path) -> None:
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lake TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                notes TEXT
            );
            CREATE TABLE swim_stints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                swim TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT
            );
            CREATE TABLE catches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                swim_stint_id INTEGER NOT NULL,
                carp_type TEXT NOT NULL,
                weight_grams INTEGER NOT NULL,
                rod TEXT NOT NULL,
                caught_at TEXT NOT NULL,
                notes TEXT,
                moon_illumination_pct REAL NOT NULL,
                moon_phase TEXT NOT NULL
            );
            """
        )
        conn.commit()


def test_resolve_db_path_and_labels() -> None:
    assert resolve_db_path(False) == LIVE_DB_PATH
    assert resolve_db_path(True) == TEST_DB_PATH
    assert get_environment_label(False) == "Live"
    assert get_environment_label(True) == "Test"


def test_assert_not_live_db_blocks_live_and_allows_test(tmp_path: Path) -> None:
    live_path = tmp_path / "fishing.db"
    test_path = tmp_path / "fishing_test.db"

    # Identical path raises
    with pytest.raises(ValueError, match="live database"):
        assert_not_live_db(live_path, live_db_path=live_path)

    # Equivalent unnormalized path also raises
    equivalent_live = tmp_path / "." / "fishing.db"
    with pytest.raises(ValueError, match="live database"):
        assert_not_live_db(equivalent_live, live_db_path=live_path)

    # Separate test path passes cleanly
    assert_not_live_db(test_path, live_db_path=live_path)


def test_is_database_empty_when_missing_or_zero_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "fishing_test.db"
    assert is_database_empty(db_path) is True

    _create_empty_schema(db_path)
    assert is_database_empty(db_path) is True


def test_is_database_empty_false_when_any_table_has_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "fishing_test.db"
    _create_empty_schema(db_path)

    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "INSERT INTO sessions (lake, started_at, ended_at, notes) VALUES (?, ?, ?, ?)",
            ("Pit 2", "2026-05-10T18:00:00Z", "2026-05-11T10:00:00Z", None),
        )
        conn.commit()

    assert is_database_empty(db_path) is False


def test_is_database_empty_detects_orphaned_catch_row(tmp_path: Path) -> None:
    db_path = tmp_path / "fishing_test.db"
    _create_empty_schema(db_path)

    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            """
            INSERT INTO catches (
                session_id, swim_stint_id, carp_type, weight_grams, rod,
                caught_at, notes, moon_illumination_pct, moon_phase
            ) VALUES (1, 1, 'Mirror', 12000, 'Left', '2026-05-10T20:00:00Z', NULL, 50.0, 'First Quarter')
            """
        )
        conn.commit()

    assert is_database_empty(db_path) is False


def test_build_backup_filename_distinguishes_live_and_test() -> None:
    fixed_time = datetime(2026, 12, 4, 19, 30, 5, tzinfo=timezone.utc)

    assert (
        build_backup_filename(is_test_mode=False, now=fixed_time)
        == "fishing_live_backup_20261204_193005.json"
    )
    assert (
        build_backup_filename(is_test_mode=True, now=fixed_time)
        == "fishing_test_backup_20261204_193005.json"
    )