"""Headless tests verifying db.py and env.py routing through the Turso connection factory."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.database import connection, db, env
from src.database.config import TURSO_TOKEN_ENV, TURSO_URL_ENV


def _configure_fake_turso(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[Path, Path, list[tuple[str, str]]]:
    """Wire a fake remote libSQL backend backed by a separate tuple-returning SQLite file."""
    remote_backing_file = tmp_path / "simulated_turso_remote.db"
    fake_live_path = tmp_path / "nonexistent_local_live.db"
    connector_calls: list[tuple[str, str]] = []

    def fake_connector(url: str, token: str) -> sqlite3.Connection:
        connector_calls.append((url, token))
        # Plain sqlite3.connect without row_factory mimics libsql returning raw tuples
        return sqlite3.connect(remote_backing_file)

    monkeypatch.setenv(TURSO_URL_ENV, "libsql://dad-fishing-live.turso.io")
    monkeypatch.setenv(TURSO_TOKEN_ENV, "test-turso-token")
    monkeypatch.setattr(connection, "_default_turso_connector", fake_connector)
    monkeypatch.setattr(connection, "LIVE_DB_PATH", fake_live_path)
    monkeypatch.setattr(db, "LIVE_DB_PATH", fake_live_path)
    monkeypatch.setattr(db, "DB_PATH", fake_live_path)
    monkeypatch.setattr(env, "LIVE_DB_PATH", fake_live_path)
    connection.reset_schema_init_cache()

    return fake_live_path, remote_backing_file, connector_calls


def test_init_db_initializes_v21_schema_on_turso_and_caches_lazily(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_live_path, remote_file, calls = _configure_fake_turso(monkeypatch, tmp_path)

    # First boot initializes v2.1 schema remotely
    db.init_db(fake_live_path)
    assert len(calls) == 1
    assert not fake_live_path.exists()
    assert remote_file.exists()

    # Second call in same process hits lazy cache (zero extra remote calls)
    db.init_db(fake_live_path)
    assert len(calls) == 1

    # force=True bypasses the cache when explicitly requested
    db.init_db(fake_live_path, force=True)
    assert len(calls) == 2

    # Verify locked v2.1 tables and columns exist on the remote DB
    with sqlite3.connect(remote_file) as raw:
        tables = {
            row[0]
            for row in raw.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
        }
        columns = {row[1] for row in raw.execute("PRAGMA table_info(catches);").fetchall()}

    assert {"sessions", "swim_stints", "catches", "lake_locations"}.issubset(tables)
    for col_name, _ in db.CATCHES_V21_COLUMNS:
        assert col_name in columns


def test_db_crud_and_is_database_empty_work_via_turso_without_local_live_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_live_path, _, _ = _configure_fake_turso(monkeypatch, tmp_path)

    db.init_db(fake_live_path)
    assert not fake_live_path.exists()
    assert env.is_database_empty(fake_live_path, live_db_path=fake_live_path) is True

    session_id = db.start_session(
        lake_name="Pit 2",
        starting_swim="The Point",
        start_time="2026-06-01T18:00",
        db_path=fake_live_path,
    )
    catch_id = db.log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=13608,
        caught_at="2026-06-01T22:15",
        db_path=fake_live_path,
        bait="Cell Boilie",
        rig="Ronnie Rig",
        air_pressure_hpa=1012.5,
        photo_key="live/catches/demo.webp",
    )
    db.upsert_lake_location("Pit 2", 52.0406, -0.7594, db_path=fake_live_path)

    # Even though fake_live_path does not exist locally, Turso has data
    assert not fake_live_path.exists()
    assert env.is_database_empty(fake_live_path, live_db_path=fake_live_path) is False

    # Edit tackle while preserving automated fields via sentinel defaults
    updated = db.update_catch(
        catch_id=catch_id,
        carp_type="Mirror",
        rod="Left",
        weight_grams=13608,
        swim_name="The Point",
        caught_at="2026-06-01T22:15",
        db_path=fake_live_path,
        bait="Pink Pop-Up",
    )["catch"]
    assert updated["bait"] == "Pink Pop-Up"
    assert updated["rig"] == "Ronnie Rig"
    assert updated["air_pressure_hpa"] == pytest.approx(1012.5)
    assert updated["photo_key"] == "live/catches/demo.webp"
    assert len(db.query_catches(db_path=fake_live_path, bait="pink pop-up")) == 1


def test_test_mode_stays_local_and_live_guard_still_blocks_turso_live(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_live_path, _, calls = _configure_fake_turso(monkeypatch, tmp_path)
    test_db_path = tmp_path / "fishing_test.db"

    # Destructive test helper must still refuse Live mode even when Turso is active
    with pytest.raises(ValueError, match="Safety guard triggered"):
        db.clear_test_database(db_path=fake_live_path, live_db_path=fake_live_path)

    # Test mode must bypass Turso completely and stay on local SQLite
    db.init_db(test_db_path)
    db.start_session("Test Lake", "Swim 1", "2026-06-02T08:00", db_path=test_db_path)
    assert test_db_path.exists()
    assert len(calls) == 0
    assert env.is_database_empty(test_db_path, live_db_path=fake_live_path) is False

    db.clear_test_database(db_path=test_db_path, live_db_path=fake_live_path)
    assert env.is_database_empty(test_db_path, live_db_path=fake_live_path) is True
    assert len(calls) == 0