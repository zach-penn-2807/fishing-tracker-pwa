"""Headless tests verifying transfer_db.py routing and atomic rollback parity on SQLite and Turso."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from src.database import connection, db, env, transfer_db
from src.database.config import TURSO_TOKEN_ENV, TURSO_URL_ENV


class _FailOnNthCatchInsertWrapper:
    """Proxy connection that raises an OperationalError on the Nth INSERT INTO catches."""

    def __init__(self, inner: Any, fail_on_catch_insert: int) -> None:
        self._inner = inner
        self._fail_on_catch_insert = fail_on_catch_insert
        self._catch_inserts = 0

    def execute(self, sql: str, parameters: Any = ()) -> Any:
        if "INSERT INTO catches" in sql:
            self._catch_inserts += 1
            if self._catch_inserts == self._fail_on_catch_insert:
                raise sqlite3.OperationalError("Simulated mid-import failure")
        return self._inner.execute(sql, parameters) if parameters else self._inner.execute(sql)

    def executescript(self, sql_script: str) -> Any:
        return self._inner.executescript(sql_script)

    def commit(self) -> None:
        self._inner.commit()

    def rollback(self) -> None:
        self._inner.rollback()

    def close(self) -> None:
        self._inner.close()

    def __enter__(self) -> _FailOnNthCatchInsertWrapper:
        self._inner.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> Any:
        return self._inner.__exit__(exc_type, exc_val, exc_tb)


def _setup_backend(
    backend: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Path:
    """Configure either local SQLite or a simulated Turso backend and return target db_path."""
    connection.reset_schema_init_cache()
    if backend == "sqlite":
        monkeypatch.delenv(TURSO_URL_ENV, raising=False)
        monkeypatch.delenv(TURSO_TOKEN_ENV, raising=False)
        return tmp_path / "local_transfer.db"

    remote_backing_file = tmp_path / "simulated_turso_transfer.db"
    fake_live_path = tmp_path / "nonexistent_local_live.db"

    def fake_connector(url: str, token: str) -> sqlite3.Connection:
        return sqlite3.connect(remote_backing_file)

    monkeypatch.setenv(TURSO_URL_ENV, "libsql://dad-fishing-live.turso.io")
    monkeypatch.setenv(TURSO_TOKEN_ENV, "test-turso-token")
    monkeypatch.setattr(connection, "_default_turso_connector", fake_connector)
    monkeypatch.setattr(connection, "LIVE_DB_PATH", fake_live_path)
    monkeypatch.setattr(db, "LIVE_DB_PATH", fake_live_path)
    monkeypatch.setattr(db, "DB_PATH", fake_live_path)
    monkeypatch.setattr(env, "LIVE_DB_PATH", fake_live_path)
    monkeypatch.setattr(transfer_db, "LIVE_DB_PATH", fake_live_path)
    monkeypatch.setattr(transfer_db, "DEFAULT_DB_PATH", fake_live_path)
    return fake_live_path


def _seed_baseline_record(target_path: Path) -> None:
    """Populate one baseline session, stint, catch, and lake location."""
    db.init_db(target_path)
    sid = db.start_session("Pit 2", "The Point", "2026-05-10T18:00", db_path=target_path)
    stints = db.get_session_stints(sid, db_path=target_path)
    db.log_catch(
        session_id=sid,
        swim_stint_id=stints[0]["id"],
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=13608,
        caught_at="2026-05-11T04:15",
        db_path=target_path,
        bait="Cell Boilie",
        rig="Ronnie Rig",
        air_pressure_hpa=1014.2,
    )
    db.end_session(sid, "2026-05-12T10:00", db_path=target_path)
    db.upsert_lake_location("Pit 2", 52.0406, -0.7594, db_path=target_path)


def _sample_two_catch_bundle() -> dict[str, Any]:
    """Return a valid v2.1 bundle containing two catches and one new lake location."""
    return {
        "format_version": "2.1",
        "exported_at": "2026-12-08T12:00:00Z",
        "source": "test_suite",
        "lake_locations": [
            {"lake": "Willow Lake", "latitude": 52.1000, "longitude": -0.8000},
        ],
        "sessions": [
            {
                "temp_session_id": "sess_new_01",
                "lake_name": "Willow Lake",
                "start_time": "2026-06-01T18:00",
                "end_time": "2026-06-02T10:00",
                "notes": "Overnighter",
                "swim_stints": [
                    {
                        "temp_stint_id": "stint_new_01",
                        "swim_name": "Bay 3",
                        "started_at": "2026-06-01T18:00",
                        "ended_at": "2026-06-02T10:00",
                    }
                ],
                "catches": [
                    {
                        "temp_stint_id": "stint_new_01",
                        "lake_name": "Willow Lake",
                        "swim_name": "Bay 3",
                        "carp_type": "Common",
                        "rod": "Middle",
                        "weight_grams": 9500,
                        "caught_at": "2026-06-01T21:00",
                        "moon_illumination_pct": 55.0,
                        "moon_phase": "Waxing Gibbous",
                        "bait": "Sweetcorn",
                        "rig": "Blowback",
                    },
                    {
                        "temp_stint_id": "stint_new_01",
                        "lake_name": "Willow Lake",
                        "swim_name": "Bay 3",
                        "carp_type": "Mirror",
                        "rod": "Right",
                        "weight_grams": 11200,
                        "caught_at": "2026-06-02T03:30",
                        "moon_illumination_pct": 56.0,
                        "moon_phase": "Waxing Gibbous",
                        "bait": "Pink Pop-Up",
                        "rig": "Ronnie Rig",
                    },
                ],
            }
        ],
    }


def test_v21_export_and_replace_round_trip_on_turso(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target_path = _setup_backend("turso", monkeypatch, tmp_path)
    _seed_baseline_record(target_path)

    exported = transfer_db.export_v2_bundle(db_path=target_path)
    assert exported["format_version"] == "2.1"
    assert len(exported["sessions"]) == 1
    assert exported["lake_locations"] == [
        {"lake": "Pit 2", "latitude": 52.0406, "longitude": -0.7594}
    ]
    assert exported["sessions"][0]["catches"][0]["bait"] == "Cell Boilie"
    assert exported["sessions"][0]["catches"][0]["air_pressure_hpa"] == pytest.approx(1014.2)

    # Re-import via Replace All on Turso and verify full fidelity
    report = transfer_db.import_v2_bundle(exported, mode="replace", db_path=target_path)
    assert report.sessions_inserted == 1
    assert report.catches_inserted == 1
    assert report.lake_locations_upserted == 1
    assert not target_path.exists()

    catches = db.query_catches(db_path=target_path)
    assert len(catches) == 1
    assert catches[0]["weight_grams"] == 13608
    assert catches[0]["bait"] == "Cell Boilie"
    assert db.get_lake_location("Pit 2", db_path=target_path) is not None


@pytest.mark.parametrize("backend", ["sqlite", "turso"])
def test_replace_all_rollback_preserves_existing_data_on_mid_import_error(
    backend: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target_path = _setup_backend(backend, monkeypatch, tmp_path)
    _seed_baseline_record(target_path)

    real_open = transfer_db.open_connection

    def failing_open(*args: Any, **kwargs: Any) -> _FailOnNthCatchInsertWrapper:
        return _FailOnNthCatchInsertWrapper(real_open(*args, **kwargs), fail_on_catch_insert=2)

    monkeypatch.setattr(transfer_db, "open_connection", failing_open)

    with pytest.raises(sqlite3.OperationalError, match="Simulated mid-import failure"):
        transfer_db.import_v2_bundle(
            _sample_two_catch_bundle(),
            mode="replace",
            db_path=target_path,
        )

    # Restore real open_connection to verify database state
    monkeypatch.setattr(transfer_db, "open_connection", real_open)

    sessions = db.get_all_sessions(db_path=target_path)
    catches = db.query_catches(db_path=target_path)
    locations = db.get_all_lake_locations(db_path=target_path)

    # Original baseline data must remain 100% intact despite earlier DELETEs in Replace All
    assert len(sessions) == 1
    assert sessions[0]["lake_name"] == "Pit 2"
    assert len(catches) == 1
    assert catches[0]["weight_grams"] == 13608
    assert locations == [{"lake": "Pit 2", "latitude": 52.0406, "longitude": -0.7594}]


@pytest.mark.parametrize("backend", ["sqlite", "turso"])
def test_append_rollback_leaves_zero_partial_rows_on_mid_import_error(
    backend: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target_path = _setup_backend(backend, monkeypatch, tmp_path)
    _seed_baseline_record(target_path)

    real_open = transfer_db.open_connection

    def failing_open(*args: Any, **kwargs: Any) -> _FailOnNthCatchInsertWrapper:
        return _FailOnNthCatchInsertWrapper(real_open(*args, **kwargs), fail_on_catch_insert=2)

    monkeypatch.setattr(transfer_db, "open_connection", failing_open)

    with pytest.raises(sqlite3.OperationalError, match="Simulated mid-import failure"):
        transfer_db.import_v2_bundle(
            _sample_two_catch_bundle(),
            mode="append",
            db_path=target_path,
        )

    monkeypatch.setattr(transfer_db, "open_connection", real_open)

    # Zero partial records from Willow Lake should have been committed
    sessions = db.get_all_sessions(db_path=target_path)
    catches = db.query_catches(db_path=target_path)
    locations = db.get_all_lake_locations(db_path=target_path)

    assert len(sessions) == 1
    assert sessions[0]["lake_name"] == "Pit 2"
    assert len(catches) == 1
    assert db.get_lake_location("Willow Lake", db_path=target_path) is None
    assert len(locations) == 1


def test_append_duplicate_detection_and_deflag_override_on_turso(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target_path = _setup_backend("turso", monkeypatch, tmp_path)
    _seed_baseline_record(target_path)
    exported = transfer_db.export_v2_bundle(db_path=target_path)

    preview = transfer_db.preview_import_bundle(exported, mode="append", db_path=target_path)
    assert len(preview.flagged_matches) == 1
    assert preview.flagged_matches[0].reason == "existing_db"

    # Default append skips the duplicate catch
    skipped_report = transfer_db.import_v2_bundle(exported, mode="append", db_path=target_path)
    assert skipped_report.catches_inserted == 0
    assert skipped_report.catches_skipped == 1

    # Deflagging overrides the skip and imports the catch
    catch_ref = preview.flagged_matches[0].catch_ref
    deflag_report = transfer_db.import_v2_bundle(
        exported,
        mode="append",
        deflagged_catch_refs={catch_ref},
        db_path=target_path,
    )
    assert deflag_report.catches_inserted == 1
    assert deflag_report.deflagged_imported == 1
    assert len(db.query_catches(db_path=target_path)) == 2