"""Headless unit tests for Frontend Migration Phase 2: Turso Round-Trip Reduction & Bulk Queries."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from src.database import connection, db, transfer_db


class _SpyConnection:
    """Proxy around a DB connection recording executed SQL statements while delegating all ops."""

    def __init__(self, inner: Any, executed_sql: list[str]) -> None:
        self._inner = inner
        self._executed_sql = executed_sql

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> Any:
        self._executed_sql.append(" ".join(sql.split()))
        if parameters:
            return self._inner.execute(sql, parameters)
        return self._inner.execute(sql)

    def executemany(self, sql: str, seq_of_parameters: Sequence[Sequence[Any]]) -> Any:
        self._executed_sql.append(" ".join(sql.split()))
        return self._inner.executemany(sql, seq_of_parameters)

    def executescript(self, sql_script: str) -> Any:
        self._executed_sql.append(" ".join(sql_script.split()))
        return self._inner.executescript(sql_script)

    def commit(self) -> None:
        self._inner.commit()

    def rollback(self) -> None:
        self._inner.rollback()

    def close(self) -> None:
        self._inner.close()

    def __enter__(self) -> _SpyConnection:
        self._inner.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> Any:
        return self._inner.__exit__(exc_type, exc_val, exc_tb)


class _ConnectionSpy:
    """Counts open_connection() calls and records non-PRAGMA SQL statements across db & transfer_db."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.open_count = 0
        self.executed_sql: list[str] = []
        real_open = connection.open_connection

        def wrapped_open(*args: Any, **kwargs: Any) -> _SpyConnection:
            self.open_count += 1
            raw = real_open(*args, **kwargs)
            return _SpyConnection(raw, self.executed_sql)

        monkeypatch.setattr(connection, "open_connection", wrapped_open)
        monkeypatch.setattr(db, "open_connection", wrapped_open)
        monkeypatch.setattr(transfer_db, "open_connection", wrapped_open)

    def reset(self) -> None:
        self.open_count = 0
        self.executed_sql.clear()


def test_single_connection_updates_in_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "single_conn_updates.db"
    db.init_db(db_path, force=True)

    sid = db.start_session("Pit 2", "Point", start_time="2026-06-01T08:00", db_path=db_path)
    stint_1_id = db.get_session_stints(sid, db_path=db_path)[0]["id"]
    stint_2_id = db.switch_swim(sid, "Creek", switched_at="2026-06-01T12:00", db_path=db_path)
    cid = db.log_catch(
        sid,
        "Pit 2",
        "Creek",
        "Mirror",
        "Left",
        11340,
        caught_at="2026-06-01T13:00",
        swim_stint_id=stint_2_id,
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        air_pressure_hpa=1015.4,
        pressure_trend="Rising",
        wind_direction="SW",
        wind_speed_mph=9.5,
        temperature_c=17.2,
        photo_key="live/catches/demo.webp",
        moonrise_at="2026-06-01T21:00:00Z",
        moonset_at="2026-06-01T06:00:00Z",
    )

    spy = _ConnectionSpy(monkeypatch)

    # 1. update_catch: 1 connection (was 4), preserves automated fields + detects stint mismatch
    res = db.update_catch(
        catch_id=cid,
        carp_type="Common",
        rod="Right",
        weight_grams=12500,
        swim_name="Creek",
        caught_at="2026-06-01T09:30",
        description="Updated desc",
        notes="Updated notes",
        db_path=db_path,
    )
    assert spy.open_count == 1
    assert res["catch"]["carp_type"] == "Common"
    assert res["catch"]["weight_grams"] == 12500
    assert res["catch"]["bait"] == "Mainline Cell 15mm"
    assert res["catch"]["rig"] == "Ronnie Rig"
    assert res["catch"]["air_pressure_hpa"] == 1015.4
    assert res["catch"]["photo_key"] == "live/catches/demo.webp"
    assert res["catch"]["moonrise_at"] == "2026-06-01T21:00:00Z"
    assert res["stint_mismatch"] is not None
    assert res["stint_mismatch"]["id"] == stint_1_id

    # 2. update_session: 1 connection (was 2)
    spy.reset()
    updated_sess = db.update_session(
        session_id=sid,
        lake_name="Pit 2 North",
        start_time="2026-06-01T08:00",
        end_time="2026-06-01T18:00",
        notes="Great day",
        db_path=db_path,
    )
    assert spy.open_count == 1
    assert updated_sess["lake_name"] == "Pit 2 North"
    assert updated_sess["end_time"] == "2026-06-01T18:00"

    # 3. update_swim_stint: 1 connection (was 2)
    spy.reset()
    updated_stint = db.update_swim_stint(
        stint_id=stint_2_id,
        swim_name="Far Creek",
        started_at="2026-06-01T12:00",
        ended_at="2026-06-01T18:00",
        db_path=db_path,
    )
    assert spy.open_count == 1
    assert updated_stint["swim_name"] == "Far Creek"
    assert updated_stint["ended_at"] == "2026-06-01T18:00"

    # 4. upsert_lake_location: 1 connection (was 2)
    spy.reset()
    saved_loc = db.upsert_lake_location("Pit 2 North", 52.04, -0.76, db_path=db_path)
    assert spy.open_count == 1
    assert saved_loc == {"lake": "Pit 2 North", "latitude": 52.04, "longitude": -0.76}


def test_bulk_read_helpers_swims_tackle_and_match_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "bulk_reads.db"
    db.init_db(db_path, force=True)

    s1 = db.start_session("Pit 2", "Point", start_time="2026-06-01T08:00", db_path=db_path)
    db.switch_swim(s1, "Creek", switched_at="2026-06-01T12:00", db_path=db_path)
    db.log_catch(
        s1,
        "Pit 2",
        "Point",
        "Mirror",
        "Left",
        10000,
        caught_at="2026-06-01T09:00",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
    )
    db.log_catch(
        s1,
        "Pit 2",
        "Bay",  # Swim present only on catches table
        "Common",
        "Right",
        9000,
        caught_at="2026-06-01T13:00",
        db_path=db_path,
        bait="mainline cell 15mm",  # Case-insensitive duplicate preserves first casing
        rig="Blowback",
    )
    db.end_session(s1, end_time="2026-06-01T16:00", db_path=db_path)

    # Lake with a session whose sole swim stint is deleted -> 0 swims, still appears as []
    s2 = db.start_session("Empty Lake", "Temp Peg", start_time="2026-06-02T08:00", db_path=db_path)
    temp_stint_id = db.get_session_stints(s2, db_path=db_path)[0]["id"]
    db.delete_swim_stint(temp_stint_id, db_path=db_path)

    spy = _ConnectionSpy(monkeypatch)

    # 1. get_all_swims_by_lake: 1 connection, 1 query, matches per-lake legacy getters
    swims_by_lake = db.get_all_swims_by_lake(db_path=db_path)
    assert spy.open_count == 1
    assert len(spy.executed_sql) == 1
    assert swims_by_lake == {
        "Empty Lake": [],
        "Pit 2": ["Bay", "Creek", "Point"],
    }

    # 2. get_tackle_options: 1 connection, 2 queries, exact parity with individual getters
    spy.reset()
    options = db.get_tackle_options(db_path=db_path)
    assert spy.open_count == 1
    assert len(spy.executed_sql) == 2
    assert options == {
        "lakes": ["Empty Lake", "Pit 2"],
        "swims_by_lake": {"Empty Lake": [], "Pit 2": ["Bay", "Creek", "Point"]},
        "all_swims": ["Bay", "Creek", "Point"],
        "baits": ["Mainline Cell 15mm"],
        "rigs": ["Blowback", "Ronnie Rig"],
    }

    # 3. get_catch_match_keys: 1 connection, lightweight 4-column SELECT (no SELECT *)
    spy.reset()
    keys = db.get_catch_match_keys(db_path=db_path)
    assert spy.open_count == 1
    assert len(spy.executed_sql) == 1
    assert "SELECT *" not in spy.executed_sql[0].upper()
    assert keys == {
        ("2026-06-01T09:00", 10000, "Mirror", "Left"),
        ("2026-06-01T13:00", 9000, "Common", "Right"),
    }


def test_batch_update_catch_environments_partial_safety_and_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "batch_env.db"
    db.init_db(db_path, force=True)

    sid = db.start_session("Pit 2", "Point", start_time="2026-06-01T08:00", db_path=db_path)
    c_weather_and_moon = db.log_catch(
        sid,
        "Pit 2",
        "Point",
        "Mirror",
        "Left",
        12000,
        caught_at="2026-06-01T10:00",
        notes="Keep notes",
        db_path=db_path,
        bait="Cell 15mm",
        rig="Ronnie Rig",
        photo_key="live/catches/photo1.webp",
    )
    c_moon_only = db.log_catch(
        sid,
        "Pit 2",
        "Point",
        "Common",
        "Middle",
        9500,
        caught_at="2026-06-01T11:00",
        db_path=db_path,
        air_pressure_hpa=1018.0,
        pressure_trend="Steady",
        wind_direction="E",
        wind_speed_mph=6.0,
        temperature_c=16.5,
    )
    c_weather_only = db.log_catch(
        sid,
        "Pit 2",
        "Point",
        "Mirror",
        "Right",
        10500,
        caught_at="2026-06-01T12:00",
        db_path=db_path,
        moonrise_at=None,
        moonset_at="2026-06-01T05:15:00Z",
    )

    spy = _ConnectionSpy(monkeypatch)

    # Empty list or entries without environment keys open 0 connections
    assert db.batch_update_catch_environments([], db_path=db_path) == 0
    assert db.batch_update_catch_environments([{"catch_id": c_moon_only}], db_path=db_path) == 0
    assert spy.open_count == 0

    # Disallowed columns fail loud before opening any connection
    with pytest.raises(ValueError, match="Disallowed column"):
        db.batch_update_catch_environments(
            [{"catch_id": c_moon_only, "bait": "Hacked"}],
            db_path=db_path,
        )
    assert spy.open_count == 0

    # Single-connection mixed batch: full env, lunar-only (skip date), weather-only, and missing ID
    updated_count = db.batch_update_catch_environments(
        [
            {
                "catch_id": c_weather_and_moon,
                "air_pressure_hpa": 1011.5,
                "pressure_trend": "Falling",
                "wind_direction": "SW",
                "wind_speed_mph": 12.0,
                "temperature_c": 18.0,
                "moonrise_at": "2026-06-01T21:10:00Z",
                "moonset_at": "2026-06-01T05:30:00Z",
            },
            {
                "catch_id": c_moon_only,
                "moonrise_at": None,
                "moonset_at": "2026-06-01T05:30:00Z",
            },
            {
                "catch_id": c_weather_only,
                "air_pressure_hpa": 1012.0,
                "pressure_trend": "Rising",
                "wind_direction": "W",
                "wind_speed_mph": 8.0,
                "temperature_c": 19.0,
            },
            {
                "catch_id": 999_999,  # Vanished row is safely skipped
                "temperature_c": 20.0,
            },
        ],
        db_path=db_path,
    )
    assert spy.open_count == 1
    assert updated_count == 3

    row1 = db.get_catch_by_id(c_weather_and_moon, db_path=db_path)
    assert row1 is not None
    assert row1["air_pressure_hpa"] == 1011.5
    assert row1["pressure_trend"] == "Falling"
    assert row1["moonrise_at"] == "2026-06-01T21:10:00Z"
    assert row1["bait"] == "Cell 15mm"
    assert row1["rig"] == "Ronnie Rig"
    assert row1["photo_key"] == "live/catches/photo1.webp"
    assert row1["notes"] == "Keep notes"

    # Lunar-only update preserved existing weather fields
    row2 = db.get_catch_by_id(c_moon_only, db_path=db_path)
    assert row2 is not None
    assert row2["air_pressure_hpa"] == 1018.0
    assert row2["pressure_trend"] == "Steady"
    assert row2["moonrise_at"] is None
    assert row2["moonset_at"] == "2026-06-01T05:30:00Z"

    # Weather-only update preserved existing lunar skip-date fields
    row3 = db.get_catch_by_id(c_weather_only, db_path=db_path)
    assert row3 is not None
    assert row3["air_pressure_hpa"] == 1012.0
    assert row3["moonrise_at"] is None
    assert row3["moonset_at"] == "2026-06-01T05:15:00Z"
