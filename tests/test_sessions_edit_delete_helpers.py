from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.database.db import (
    delete_catch,
    delete_session,
    delete_swim_stint,
    get_active_session,
    get_session_stints,
    init_db,
    log_catch,
    query_catches,
    start_session,
    switch_swim,
    update_catch,
    update_session,
    update_swim_stint,
)
from src.services.catch_service import format_iso_minute, parse_iso_dt


def test_iso_helpers_round_trip() -> None:
    dt = datetime(2026, 6, 10, 14, 35, 42)
    iso = format_iso_minute(dt)
    assert iso == "2026-06-10T14:35"
    assert parse_iso_dt(iso) == datetime(2026, 6, 10, 14, 35)
    assert parse_iso_dt(None) is None


def test_sessions_tab_backed_edit_and_delete_flows(tmp_path: Path) -> None:
    db_path = tmp_path / "sessions_edit.db"
    init_db(db_path)

    sid = start_session("Pit 2", "Swim 1", start_time="2026-06-10T08:00", notes="Morning", db_path=db_path)
    stint_1 = get_session_stints(sid, db_path=db_path)[0]
    stint_2_id = switch_swim(sid, "Swim 2", switched_at="2026-06-10T11:00", db_path=db_path)

    cid = log_catch(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="Swim 2",
        carp_type="Mirror",
        rod="Middle",
        weight_grams=10500,
        caught_at="2026-06-10T11:30",
        swim_stint_id=stint_2_id,
        db_path=db_path,
    )

    update_session(sid, "Pit 2", "2026-06-10T08:00", end_time=None, notes="Updated session note", db_path=db_path)
    update_swim_stint(stint_1["id"], "Swim 1A", "2026-06-10T08:00", ended_at="2026-06-10T11:00", db_path=db_path)

    outcome = update_catch(
        catch_id=cid,
        carp_type="Mirror",
        rod="Middle",
        weight_grams=10500,
        swim_name="Swim 2",
        caught_at="2026-06-10T09:00",
        swim_stint_id=stint_2_id,
        db_path=db_path,
    )
    assert outcome["stint_mismatch"] is not None
    assert outcome["stint_mismatch"]["id"] == stint_1["id"]

    delete_catch(cid, db_path=db_path)
    assert query_catches(session_id=sid, db_path=db_path) == []

    # Deleting active stint returns to Swim 1A
    del_stint = delete_swim_stint(stint_2_id, db_path=db_path)
    assert del_stint["was_active"] is True
    active = get_active_session(db_path=db_path)
    assert active is not None
    assert active["active_stint"]["swim_name"] == "Swim 1A"

    # Deleting session cleans up remaining stint
    counts = delete_session(sid, db_path=db_path)
    assert counts["sessions"] == 1
    assert get_session_stints(sid, db_path=db_path) == []