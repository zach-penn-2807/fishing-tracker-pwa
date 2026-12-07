"""Unit tests for v2.1 SQLite schema migration, lake_locations, and bait/rig DB helpers."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from src.database.db import (
    CATCHES_V21_COLUMNS,
    clear_test_database,
    delete_lake_location,
    get_all_lake_locations,
    get_catch_by_id,
    get_known_baits,
    get_known_rigs,
    get_lake_location,
    init_db,
    log_catch,
    query_catches,
    start_session,
    update_catch,
    upsert_lake_location,
)
from src.database.env import is_database_empty


def _create_legacy_v20_db(db_path: Path) -> None:
    """Create a legacy v2.0 SQLite database (before v2.1 columns and lake_locations)."""
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.executescript(
                """
                CREATE TABLE sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lake_name TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    notes TEXT
                );

                CREATE TABLE swim_stints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    swim_name TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT
                );

                CREATE TABLE catches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    swim_stint_id INTEGER,
                    lake_name TEXT NOT NULL,
                    swim_name TEXT NOT NULL,
                    carp_type TEXT NOT NULL CHECK (carp_type IN ('Mirror', 'Common')),
                    rod TEXT NOT NULL CHECK (rod IN ('Left', 'Middle', 'Right')),
                    weight_grams INTEGER NOT NULL CHECK (weight_grams > 0),
                    caught_at TEXT NOT NULL,
                    moon_illumination_pct REAL NOT NULL,
                    moon_phase TEXT NOT NULL,
                    description TEXT,
                    notes TEXT,
                    synced INTEGER NOT NULL DEFAULT 1
                );
                """
            )
            conn.execute(
                "INSERT INTO sessions (lake_name, start_time, end_time, notes) VALUES (?, ?, ?, ?)",
                ("Pit 2", "2026-05-10T18:00", "2026-05-11T10:00", "Legacy session"),
            )
            conn.execute(
                "INSERT INTO swim_stints (session_id, swim_name, started_at, ended_at) VALUES (?, ?, ?, ?)",
                (1, "The Point", "2026-05-10T18:00", "2026-05-11T10:00"),
            )
            conn.execute(
                """
                INSERT INTO catches (
                    session_id, swim_stint_id, lake_name, swim_name,
                    carp_type, rod, weight_grams, caught_at,
                    moon_illumination_pct, moon_phase, description, notes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    1,
                    "Pit 2",
                    "The Point",
                    "Mirror",
                    "Left",
                    13608,
                    "2026-05-11T04:15",
                    42.5,
                    "Waxing Crescent",
                    "",
                    "Legacy catch",
                ),
            )


def test_init_db_fresh_creates_v21_columns_and_lake_locations(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh_v21.db"
    init_db(db_path)

    with closing(sqlite3.connect(db_path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(catches);").fetchall()}
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
        }

    for col_name, _ in CATCHES_V21_COLUMNS:
        assert col_name in columns
    assert "lake_locations" in tables


def test_init_db_migrates_legacy_v20_db_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v20.db"
    _create_legacy_v20_db(db_path)

    # Run twice to verify full idempotency
    init_db(db_path)
    init_db(db_path)

    migrated_catch = get_catch_by_id(1, db_path=db_path)
    assert migrated_catch is not None
    assert migrated_catch["weight_grams"] == 13608
    assert migrated_catch["notes"] == "Legacy catch"
    for col_name, _ in CATCHES_V21_COLUMNS:
        assert migrated_catch[col_name] is None


def test_log_and_update_catch_v21_fields_and_sentinel_preservation(tmp_path: Path) -> None:
    db_path = tmp_path / "catches_v21.db"
    init_db(db_path)
    session_id = start_session("Pit 2", "The Point", "2026-06-01T18:00", db_path=db_path)

    catch_id = log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11500,
        caught_at="2026-06-01T21:30",
        db_path=db_path,
        bait="  Cell Boilie  ",
        rig="Ronnie Rig ",
        air_pressure_hpa=1008.4,
        pressure_trend="Falling",
        wind_direction="SW",
        wind_speed_mph=11.5,
        temperature_c=16.2,
        photo_key="test/catches/abc.webp",
        moonrise_at="2026-06-01T20:15:00Z",
        moonset_at="2026-06-02T05:40:00Z",
    )

    saved = get_catch_by_id(catch_id, db_path=db_path)
    assert saved is not None
    assert saved["bait"] == "Cell Boilie"
    assert saved["rig"] == "Ronnie Rig"
    assert saved["air_pressure_hpa"] == pytest.approx(1008.4)
    assert saved["pressure_trend"] == "Falling"
    assert saved["wind_direction"] == "SW"
    assert saved["wind_speed_mph"] == pytest.approx(11.5)
    assert saved["temperature_c"] == pytest.approx(16.2)
    assert saved["photo_key"] == "test/catches/abc.webp"
    assert saved["moonrise_at"] == "2026-06-01T20:15:00Z"
    assert saved["moonset_at"] == "2026-06-02T05:40:00Z"

    # Edit only bait and rig; automated weather/photo/moonrise fields must remain intact
    result = update_catch(
        catch_id=catch_id,
        carp_type="Mirror",
        rod="Left",
        weight_grams=11500,
        swim_name="The Point",
        caught_at="2026-06-01T21:30",
        db_path=db_path,
        bait="Pink Pop-Up",
        rig="   ",
    )
    updated = result["catch"]
    assert updated["bait"] == "Pink Pop-Up"
    assert updated["rig"] is None
    assert updated["air_pressure_hpa"] == pytest.approx(1008.4)
    assert updated["photo_key"] == "test/catches/abc.webp"
    assert updated["moonrise_at"] == "2026-06-01T20:15:00Z"
    assert updated["moonset_at"] == "2026-06-02T05:40:00Z"


def test_get_known_baits_and_rigs_trims_and_deduplicates_case_insensitively(tmp_path: Path) -> None:
    db_path = tmp_path / "vocab.db"
    init_db(db_path)
    session_id = start_session("Pit 2", "Swim 1", "2026-06-01T10:00", db_path=db_path)

    log_catch(session_id, "Pit 2", "Swim 1", "Mirror", "Left", 10000, "2026-06-01T11:00", db_path=db_path, bait="Cell Boilie", rig="Ronnie Rig")
    log_catch(session_id, "Pit 2", "Swim 1", "Common", "Middle", 9000, "2026-06-01T12:00", db_path=db_path, bait="  cell boilie ", rig="ronnie rig")
    log_catch(session_id, "Pit 2", "Swim 1", "Mirror", "Right", 12000, "2026-06-01T13:00", db_path=db_path, bait="Sweetcorn", rig="Blowback")
    log_catch(session_id, "Pit 2", "Swim 1", "Common", "Left", 8000, "2026-06-01T14:00", db_path=db_path, bait="   ", rig=None)

    assert get_known_baits(db_path=db_path) == ["Cell Boilie", "Sweetcorn"]
    assert get_known_rigs(db_path=db_path) == ["Blowback", "Ronnie Rig"]

    filtered = query_catches(db_path=db_path, bait="cell boilie", rig="RONNIE RIG")
    assert len(filtered) == 2


def test_lake_locations_crud_and_empty_db_clear(tmp_path: Path) -> None:
    db_path = tmp_path / "locations_test.db"
    live_path = tmp_path / "live_dummy.db"
    init_db(db_path)
    assert is_database_empty(db_path) is True

    saved = upsert_lake_location("  Pit 2 ", 52.0406, -0.7594, db_path=db_path)
    assert saved == {"lake": "Pit 2", "latitude": 52.0406, "longitude": -0.7594}
    assert is_database_empty(db_path) is False

    # Upsert updates coordinates in place
    updated = upsert_lake_location("Pit 2", 52.05, -0.76, db_path=db_path)
    assert updated["latitude"] == pytest.approx(52.05)
    assert get_lake_location("Pit 2", db_path=db_path) == updated
    assert len(get_all_lake_locations(db_path=db_path)) == 1

    with pytest.raises(ValueError):
        upsert_lake_location("Pit 2", 95.0, 0.0, db_path=db_path)

    assert delete_lake_location("Pit 2", db_path=db_path) == 1
    assert get_lake_location("Pit 2", db_path=db_path) is None

    upsert_lake_location("Willow Lake", 52.1, -0.8, db_path=db_path)
    clear_test_database(db_path=db_path, live_db_path=live_path)
    assert get_all_lake_locations(db_path=db_path) == []
    assert is_database_empty(db_path) is True