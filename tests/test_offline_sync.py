"""Headless unit tests for src/utils/offline_sync.py."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.database.db import (
    get_active_session,
    get_all_sessions,
    get_session_stints,
    init_db,
    log_catch,
    query_catches,
    start_session,
    upsert_lake_location,
)
from src.utils.offline_sync import (
    build_offline_context_snapshot,
    sync_offline_queue,
)
from src.utils.weather import CatchEnvironment


def _fake_enrich_success(*_args, **_kwargs) -> CatchEnvironment:
    return CatchEnvironment(
        air_pressure_hpa=1008.4,
        pressure_trend="Falling",
        wind_direction="SW",
        wind_speed_mph=14.2,
        temperature_c=13.5,
        moonrise_at="2026-12-14T15:10:00Z",
        moonset_at="2026-12-14T06:20:00Z",
        weather_fetched=True,
        moon_fetched=True,
    )


def _fake_enrich_offline(*_args, **_kwargs) -> CatchEnvironment:
    return CatchEnvironment(
        moonrise_at="2026-12-14T15:10:00Z",
        moonset_at="2026-12-14T06:20:00Z",
        weather_fetched=False,
        moon_fetched=True,
    )


def test_build_offline_context_snapshot_captures_active_session_and_tackle(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_ctx.db"
    init_db(db_path)
    sid = start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)
    log_catch(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11340,
        caught_at="2026-12-14T20:00",
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        db_path=db_path,
    )

    snapshot = build_offline_context_snapshot(
        db_path=db_path,
        primary_unit="kg",
        now=datetime(2026, 12, 14, 21, 0, tzinfo=UTC),
    )

    assert snapshot["active_session"] == {
        "session_id": sid,
        "lake_name": "Pit 2",
        "swim_name": "The Point",
        "start_time": "2026-12-14T18:00",
    }
    assert snapshot["known_lakes"] == ["Pit 2"]
    assert snapshot["known_swims_by_lake"] == {"Pit 2": ["The Point"]}
    assert snapshot["known_baits"] == ["Mainline Cell 15mm"]
    assert snapshot["known_rigs"] == ["Ronnie Rig"]
    assert snapshot["primary_unit"] == "kg"


def test_sync_attaches_chronologically_to_active_session_and_enriches_weather(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_active.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    sid = start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)

    # Deliberately out of order to verify chronological replay.
    queue = [
        {
            "event_id": "evt_catch_2",
            "type": "catch",
            "timestamp": "2026-12-15T06:30",
            "lake_name": "Pit 2",
            "swim_name": "Stumps",
            "carp_type": "Common",
            "weight_grams": 9979,
            "rod": "Right",
            "bait": "Wafer",
            "rig": "Blowback",
            "notes": "Dawn bite",
        },
        {
            "event_id": "evt_switch_1",
            "type": "switch_swim",
            "timestamp": "2026-12-15T05:00",
            "lake_name": "Pit 2",
            "swim_name": "Stumps",
        },
        {
            "event_id": "evt_catch_1",
            "type": "catch",
            "timestamp": "2026-12-15T03:00",
            "lake_name": "Pit 2",
            "swim_name": "The Point",
            "carp_type": "Mirror",
            "weight_grams": 12700,
            "rod": "Left",
            "bait": "Cell Boilie",
            "rig": "Ronnie Rig",
            "notes": "3am screamer",
        },
    ]

    report = sync_offline_queue(queue, db_path=db_path, enrich_fn=_fake_enrich_success)

    assert report.synced_count == 3
    assert report.duplicate_count == 0
    assert report.failed_count == 0
    assert set(report.clearable_event_ids) == {"evt_catch_1", "evt_switch_1", "evt_catch_2"}

    # Still one single active session with 2 chronological stints.
    sessions = get_all_sessions(db_path=db_path)
    assert len(sessions) == 1
    assert sessions[0]["id"] == sid

    stints = get_session_stints(sid, db_path=db_path)
    assert [s["swim_name"] for s in stints] == ["The Point", "Stumps"]
    assert stints[0]["ended_at"] == "2026-12-15T05:00"
    assert stints[1]["started_at"] == "2026-12-15T05:00"

    catches = query_catches(session_id=sid, db_path=db_path)
    assert len(catches) == 2
    by_time = {c["caught_at"]: c for c in catches}

    first_catch = by_time["2026-12-15T03:00"]
    assert first_catch["swim_stint_id"] == stints[0]["id"]
    assert first_catch["swim_name"] == "The Point"
    assert first_catch["bait"] == "Cell Boilie"
    assert first_catch["rig"] == "Ronnie Rig"
    assert first_catch["air_pressure_hpa"] == 1008.4
    assert first_catch["pressure_trend"] == "Falling"
    assert first_catch["moon_phase"]

    second_catch = by_time["2026-12-15T06:30"]
    assert second_catch["swim_stint_id"] == stints[1]["id"]
    assert second_catch["swim_name"] == "Stumps"


def test_sync_creates_new_session_and_honours_same_timestamp_order(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_new_sess.db"
    init_db(db_path)

    queue = [
        {
            "event_id": "evt_end",
            "type": "end_session",
            "timestamp": "2026-12-14T12:00",
        },
        {
            "event_id": "evt_catch",
            "type": "catch",
            "timestamp": "2026-12-14T08:00",
            "lake_name": "Linch Hill",
            "swim_name": "Bays",
            "carp_type": "Mirror",
            "weight_grams": 14061,
            "rod": "Middle",
        },
        {
            "event_id": "evt_start",
            "type": "start_session",
            "timestamp": "2026-12-14T08:00",
            "lake_name": "Linch Hill",
            "swim_name": "Bays",
            "notes": "Arrived with no signal",
        },
    ]

    report = sync_offline_queue(queue, db_path=db_path, enrich_fn=_fake_enrich_offline)

    assert report.synced_count == 3
    assert report.failed_count == 0
    assert get_active_session(db_path=db_path) is None

    sessions = get_all_sessions(db_path=db_path)
    assert len(sessions) == 1
    assert sessions[0]["lake_name"] == "Linch Hill"
    assert sessions[0]["start_time"] == "2026-12-14T08:00"
    assert sessions[0]["end_time"] == "2026-12-14T12:00"
    assert sessions[0]["total_catches"] == 1


def test_sync_4_field_duplicate_guard_clears_already_synced_entries(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_dupes.db"
    init_db(db_path)
    sid = start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)
    log_catch(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11340,
        caught_at="2026-12-14T21:15",
        db_path=db_path,
    )

    queue = [
        {
            "event_id": "evt_dup_1",
            "type": "catch",
            "timestamp": "2026-12-14T21:15",
            "lake_name": "Pit 2",
            "swim_name": "The Point",
            "carp_type": "Mirror",
            "weight_grams": 11340,
            "rod": "Left",
        },
    ]

    report = sync_offline_queue(queue, db_path=db_path, enrich_fn=_fake_enrich_success)

    assert report.synced_count == 0
    assert report.duplicate_count == 1
    assert report.failed_count == 0
    assert report.clearable_event_ids == ("evt_dup_1",)
    assert len(query_catches(db_path=db_path)) == 1


def test_sync_weather_offline_fallback_still_commits_catch(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_weather_fail.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)

    queue = [
        {
            "event_id": "evt_c1",
            "type": "catch",
            "timestamp": "2026-12-14T22:00",
            "carp_type": "Common",
            "weight_grams": 8500,
            "rod": "Right",
        }
    ]

    report = sync_offline_queue(queue, db_path=db_path, enrich_fn=_fake_enrich_offline)

    assert report.synced_count == 1
    assert report.synced[0].weather_enriched is False
    assert report.clearable_event_ids == ("evt_c1",)
    catches = query_catches(db_path=db_path)
    assert len(catches) == 1
    assert catches[0]["air_pressure_hpa"] is None
    assert catches[0]["moonrise_at"] == "2026-12-14T15:10:00Z"


def test_sync_isolates_partial_failures_and_clears_only_verified_ids(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_partial.db"
    init_db(db_path)
    start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)

    queue = [
        {
            "event_id": "evt_good",
            "type": "catch",
            "timestamp": "2026-12-14T19:00",
            "carp_type": "Mirror",
            "weight_grams": 10000,
            "rod": "Left",
        },
        {
            "event_id": "evt_bad_weight",
            "type": "catch",
            "timestamp": "2026-12-14T19:15",
            "carp_type": "Mirror",
            "weight_grams": 0,
            "rod": "Left",
        },
        {
            "event_id": "evt_bad_switch",
            "type": "switch_swim",
            "timestamp": "2026-12-14T17:00",  # Earlier than 18:00 stint start
            "swim_name": "Stumps",
        },
    ]

    report = sync_offline_queue(queue, db_path=db_path, enrich_fn=_fake_enrich_offline)

    assert report.synced_count == 1
    assert report.failed_count == 2
    assert report.clearable_event_ids == ("evt_good",)
    assert {f.event_id for f in report.failed} == {"evt_bad_weight", "evt_bad_switch"}
    assert len(query_catches(db_path=db_path)) == 1