"""Headless unit tests for Frontend Migration Phase 2: Turso Round-Trip Reduction & Bulk Queries."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.database import connection, db, transfer_db
from src.utils import nlq, nlq_engine, offline_sync, weather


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


def test_export_v2_bundle_uses_constant_bulk_queries_across_10_sessions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "bulk_export.db"
    db.init_db(db_path, force=True)
    db.upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    db.upsert_lake_location("Willow Lake", 52.10, -0.80, db_path=db_path)

    for idx in range(10):
        lake = "Pit 2" if idx % 2 == 0 else "Willow Lake"
        day = idx + 1
        sid = db.start_session(
            lake,
            f"Swim A{idx}",
            start_time=f"2026-05-{day:02d}T06:00",
            notes=f"Session {idx}",
            db_path=db_path,
        )
        stint_1_id = db.get_session_stints(sid, db_path=db_path)[0]["id"]
        stint_2_id = db.switch_swim(
            sid,
            f"Swim B{idx}",
            switched_at=f"2026-05-{day:02d}T12:00",
            db_path=db_path,
        )
        db.log_catch(
            sid,
            lake,
            f"Swim A{idx}",
            "Mirror",
            "Left",
            10000 + idx * 100,
            caught_at=f"2026-05-{day:02d}T08:00",
            swim_stint_id=stint_1_id,
            db_path=db_path,
        )
        db.log_catch(
            sid,
            lake,
            f"Swim B{idx}",
            "Common",
            "Right",
            11000 + idx * 100,
            caught_at=f"2026-05-{day:02d}T14:00",
            swim_stint_id=stint_2_id,
            db_path=db_path,
        )
        db.end_session(sid, end_time=f"2026-05-{day:02d}T18:00", db_path=db_path)

    spy = _ConnectionSpy(monkeypatch)

    # 1. Unfiltered export across 10 sessions -> 1 connection, <= 4 queries (not 2*10+2=22!)
    full_bundle = transfer_db.export_v2_bundle(db_path=db_path)
    assert spy.open_count == 1
    assert len(spy.executed_sql) <= 4
    assert len(full_bundle["sessions"]) == 10
    assert len(full_bundle["lake_locations"]) == 2
    for idx, sess in enumerate(full_bundle["sessions"]):
        assert len(sess["swim_stints"]) == 2
        assert len(sess["catches"]) == 2
        assert sess["catches"][0]["temp_stint_id"] == sess["swim_stints"][0]["temp_stint_id"]
        assert sess["catches"][1]["temp_stint_id"] == sess["swim_stints"][1]["temp_stint_id"]
        assert sess["notes"] == f"Session {idx}"

    # 2. Filtered export (5 Pit 2 sessions) -> 1 connection, <= 4 queries
    spy.reset()
    filtered_bundle = transfer_db.export_v2_bundle(lake_name="Pit 2", db_path=db_path)
    assert spy.open_count == 1
    assert len(spy.executed_sql) <= 4
    assert len(filtered_bundle["sessions"]) == 5
    assert [loc["lake"] for loc in filtered_bundle["lake_locations"]] == ["Pit 2"]

    # 3. Empty filter match -> skips stint/catch queries cleanly
    spy.reset()
    empty_bundle = transfer_db.export_v2_bundle(lake_name="No Such Lake", db_path=db_path)
    assert spy.open_count == 1
    assert len(spy.executed_sql) <= 2
    assert empty_bundle["sessions"] == []


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_backfill_missing_environment_commits_all_updates_in_one_connection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "batched_backfill.db"
    db.init_db(db_path, force=True)
    db.upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)

    sid = db.start_session("Pit 2", "Point", start_time="2025-05-10T06:00", db_path=db_path)
    weather_cids: list[int] = []
    for hour in (10, 11, 12, 13):
        weather_cids.append(
            db.log_catch(
                sid,
                "Pit 2",
                "Point",
                "Mirror",
                "Left",
                12000 + hour * 10,
                caught_at=f"2025-05-10T{hour:02d}:00",
                notes=f"Note {hour}",
                db_path=db_path,
                bait="Cell 15mm",
                rig="Ronnie Rig",
                photo_key=f"live/catches/p_{hour}.webp",
            )
        )
    moon_only_cids: list[int] = []
    for hour in (14, 15):
        moon_only_cids.append(
            db.log_catch(
                sid,
                "Pit 2",
                "Point",
                "Common",
                "Right",
                9500 + hour * 10,
                caught_at=f"2025-05-10T{hour:02d}:00",
                db_path=db_path,
                air_pressure_hpa=1016.0,
                pressure_trend="Steady",
                wind_direction="SW",
                wind_speed_mph=7.0,
                temperature_c=17.5,
            )
        )

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
        return _FakeHttpResponse(
            {
                "hourly": {
                    "time": [f"2025-05-10T{h:02d}:00" for h in range(4, 16)],
                    "pressure_msl": [1010.0 + i * 0.5 for i in range(12)],
                    "wind_speed_10m": [8.0] * 12,
                    "wind_direction_10m": [225.0] * 12,
                    "temperature_2m": [16.0] * 12,
                }
            }
        )

    spy = _ConnectionSpy(monkeypatch)
    report = weather.backfill_missing_environment(
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=fake_opener,
    )

    # 3 connections total: 1 candidates read + 1 locations read + 1 single batch write (was 2 + 4*6 = 26!)
    assert spy.open_count == 3
    assert report.total_candidates == 6
    assert report.weather_updated == 4
    assert report.moon_updated == 6
    assert report.failed_weather == 0
    assert report.api_calls == 1

    # Verify protected columns untouched and environment populated
    first_weather = db.get_catch_by_id(weather_cids[0], db_path=db_path)
    assert first_weather is not None
    assert first_weather["air_pressure_hpa"] is not None
    assert first_weather["moonrise_at"] is not None
    assert first_weather["bait"] == "Cell 15mm"
    assert first_weather["rig"] == "Ronnie Rig"
    assert first_weather["photo_key"] == "live/catches/p_10.webp"
    assert first_weather["notes"] == "Note 10"

    first_moon = db.get_catch_by_id(moon_only_cids[0], db_path=db_path)
    assert first_moon is not None
    assert first_moon["air_pressure_hpa"] == 1016.0
    assert first_moon["moonrise_at"] is not None


def test_offline_context_snapshot_runs_in_o1_connections_across_five_lakes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "offline_o1.db"
    db.init_db(db_path, force=True)

    for idx in range(4):
        lake = f"Lake {idx + 1}"
        sid = db.start_session(
            lake,
            f"Peg {idx + 1}A",
            start_time=f"2026-06-0{idx + 1}T08:00",
            db_path=db_path,
        )
        db.switch_swim(sid, f"Peg {idx + 1}B", switched_at=f"2026-06-0{idx + 1}T12:00", db_path=db_path)
        db.log_catch(
            sid,
            lake,
            f"Peg {idx + 1}A",
            "Mirror",
            "Left",
            10000 + idx * 500,
            caught_at=f"2026-06-0{idx + 1}T10:00",
            db_path=db_path,
            bait=f"Bait {idx + 1}",
            rig=f"Rig {idx + 1}",
        )
        db.end_session(sid, end_time=f"2026-06-0{idx + 1}T18:00", db_path=db_path)

    # 5th lake: active session with its stint deleted -> 0 swims, still included as []
    s5 = db.start_session("Lake 5 Empty", "Temp", start_time="2026-06-10T08:00", db_path=db_path)
    temp_stint = db.get_session_stints(s5, db_path=db_path)[0]["id"]
    db.delete_swim_stint(temp_stint, db_path=db_path)

    spy = _ConnectionSpy(monkeypatch)
    snapshot = offline_sync.build_offline_context_snapshot(
        db_path=db_path,
        primary_unit="lb",
        now=datetime(2026, 6, 10, 9, 0, tzinfo=UTC),
    )

    # 2 connections total (get_active_session + get_tackle_options) regardless of 5 lakes (was 10!)
    assert spy.open_count == 2
    assert len(snapshot["known_lakes"]) == 5
    assert snapshot["known_swims_by_lake"]["Lake 5 Empty"] == []
    assert snapshot["known_swims_by_lake"]["Lake 1"] == ["Peg 1A", "Peg 1B"]
    assert len(snapshot["all_swims"]) == 8
    assert snapshot["known_baits"] == ["Bait 1", "Bait 2", "Bait 3", "Bait 4"]
    assert snapshot["known_rigs"] == ["Rig 1", "Rig 2", "Rig 3", "Rig 4"]
    assert snapshot["active_session"] is not None
    assert snapshot["active_session"]["lake_name"] == "Lake 5 Empty"


def test_sync_offline_queue_uses_lightweight_match_keys_and_memoizes_lake_locations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "offline_sync_perf.db"
    db.init_db(db_path, force=True)
    db.upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    db.start_session("Pit 2", "Point", start_time="2026-06-10T08:00", db_path=db_path)

    queue = [
        {
            "event_id": f"evt_c{i}",
            "type": "catch",
            "timestamp": f"2026-06-10T{9 + i:02d}:00",
            "lake_name": "Pit 2",
            "swim_name": "Point",
            "carp_type": "Mirror",
            "weight_grams": 10000 + i * 250,
            "rod": "Left",
        }
        for i in range(3)
    ]

    def fake_enrich(*_args: Any, **_kwargs: Any) -> weather.CatchEnvironment:
        return weather.CatchEnvironment(
            air_pressure_hpa=1012.0,
            pressure_trend="Steady",
            wind_direction="SW",
            wind_speed_mph=9.0,
            temperature_c=17.0,
            moonrise_at="2026-06-10T21:00:00Z",
            moonset_at="2026-06-10T05:00:00Z",
            weather_fetched=True,
            moon_fetched=True,
        )

    spy = _ConnectionSpy(monkeypatch)
    report = offline_sync.sync_offline_queue(queue, db_path=db_path, enrich_fn=fake_enrich)

    assert report.synced_count == 3
    assert report.failed_count == 0
    # Duplicate key load used lightweight 4-column query, never SELECT * FROM catches
    assert not any("SELECT * FROM catches" in sql for sql in spy.executed_sql)
    assert any("SELECT caught_at, weight_grams, carp_type, rod FROM catches" in sql for sql in spy.executed_sql)
    # Lake location queried only once across all 3 catches on Pit 2
    loc_queries = [sql for sql in spy.executed_sql if "FROM lake_locations" in sql]
    assert len(loc_queries) == 1


def test_ask_logbook_cache_fast_path_skips_vocabulary_reads_and_respects_scopes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nlq.clear_nlq_cache()
    db_path = tmp_path / "nlq_perf.db"
    db.init_db(db_path, force=True)

    sid = db.start_session("Pit 2", "Point", start_time="2026-06-01T08:00", db_path=db_path)
    db.log_catch(
        sid,
        "Pit 2",
        "Point",
        "Mirror",
        "Left",
        11340,
        caught_at="2026-06-01T10:00",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
    )
    db.end_session(sid, end_time="2026-06-01T18:00", db_path=db_path)

    cfg = nlq.GeminiConfig(api_key="fake-key", model="gemini-3.5-flash-lite")
    llm_calls = 0

    def fake_caller(
        _cfg: nlq.GeminiConfig,
        _sys: str,
        _prompt: str,
        _timeout: float,
    ) -> dict[str, Any]:
        nonlocal llm_calls
        llm_calls += 1
        return {
            "is_supported": True,
            "carp_type": "Mirror",
            "aggregation_intent": "summary",
            "recommended_chart": "weight_distribution",
        }

    vocab_calls = 0
    real_load_vocab = nlq_engine.load_nlq_vocabulary

    def counting_load_vocab(*, db_path: Path | str | None, scope_id: str) -> nlq.NLQVocabulary:
        nonlocal vocab_calls
        vocab_calls += 1
        return real_load_vocab(db_path=db_path, scope_id=scope_id)

    monkeypatch.setattr(nlq_engine, "load_nlq_vocabulary", counting_load_vocab)
    spy = _ConnectionSpy(monkeypatch)

    # 1. Blank question and unconfigured Gemini open 0 DB connections
    blank_res = nlq_engine.ask_logbook(
        "   ",
        db_path=db_path,
        scope_id="scope_a",
        config=cfg,
        today_uk="2026-06-02",
        llm_caller=fake_caller,
    )
    assert blank_res.error_code == "empty_question"
    assert spy.open_count == 0

    unconfigured_res = nlq_engine.ask_logbook(
        "Best mirrors?",
        db_path=db_path,
        scope_id="scope_a",
        config=None,
        today_uk="2026-06-02",
        llm_caller=fake_caller,
    )
    assert unconfigured_res.error_code == "not_configured"
    assert spy.open_count == 0
    assert vocab_calls == 0

    # 2. First call (cache miss): 1 vocab connection + 1 catch query (catch-level filter -> effort_safe=False)
    first_res = nlq_engine.ask_logbook(
        "Show my mirror catches",
        db_path=db_path,
        scope_id="scope_a",
        config=cfg,
        today_uk="2026-06-02",
        llm_caller=fake_caller,
    )
    assert first_res.from_cache is False
    assert first_res.total_matched == 1
    assert vocab_calls == 1
    assert llm_calls == 1
    assert spy.open_count == 2  # 1 for get_tackle_options + 1 for query_catches

    # Log a second mirror so we prove cached translation still executes against fresh DB rows
    db.log_catch(
        sid,
        "Pit 2",
        "Point",
        "Mirror",
        "Right",
        13608,
        caught_at="2026-06-01T14:00",
        db_path=db_path,
        bait="Krill",
        rig="Blowback",
    )

    # 3. Cached repeat (different spacing/casing): 0 vocab DB queries, 0 LLM calls, fresh DB rows!
    spy.reset()
    cached_res = nlq_engine.ask_logbook(
        "  show   MY mirror catches ",
        db_path=db_path,
        scope_id="scope_a",
        config=cfg,
        today_uk="2026-06-02",
        llm_caller=fake_caller,
    )
    assert cached_res.from_cache is True
    assert cached_res.total_matched == 2
    assert vocab_calls == 1  # Still 1 — skipped load_nlq_vocabulary completely!
    assert llm_calls == 1
    assert spy.open_count == 1  # Only query_catches ran!

    # 4. Different scope_id does not reuse scope_a cache
    spy.reset()
    other_scope_res = nlq_engine.ask_logbook(
        "Show my mirror catches",
        db_path=db_path,
        scope_id="scope_b",
        config=cfg,
        today_uk="2026-06-02",
        llm_caller=fake_caller,
    )
    assert other_scope_res.from_cache is False
    assert vocab_calls == 2
    assert llm_calls == 2
    assert spy.open_count == 2

    # 5. clear_nlq_cache() invalidates both vocab-hash and scope caches
    nlq.clear_nlq_cache()
    spy.reset()
    after_clear_res = nlq_engine.ask_logbook(
        "Show my mirror catches",
        db_path=db_path,
        scope_id="scope_a",
        config=cfg,
        today_uk="2026-06-02",
        llm_caller=fake_caller,
    )
    assert after_clear_res.from_cache is False
    assert vocab_calls == 3
    assert llm_calls == 3
    nlq.clear_nlq_cache()
