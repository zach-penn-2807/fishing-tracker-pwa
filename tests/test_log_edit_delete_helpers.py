from __future__ import annotations

from datetime import datetime, time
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
from src.ui.log_tab import _combine_today_time, _format_iso_minute, _parse_iso_dt


def test_log_datetime_helpers() -> None:
    now = datetime.now()
    combined = _combine_today_time(time(9, 45))
    assert combined == f"{now.date().isoformat()}T09:45"

    iso = _format_iso_minute(datetime(2026, 6, 12, 18, 5, 30))
    assert iso == "2026-06-12T18:05"
    assert _parse_iso_dt(iso) == datetime(2026, 6, 12, 18, 5)


def test_active_session_edit_and_delete_flows(tmp_path: Path) -> None:
    db_path = tmp_path / "log_edit.db"
    init_db(db_path)

    sid = start_session("Linear", "St Johns", start_time="2026-06-12T07:00", notes="Initial", db_path=db_path)
    stint_1 = get_session_stints(sid, db_path=db_path)[0]
    stint_2_id = switch_swim(sid, "Oxlease", switched_at="2026-06-12T10:00", db_path=db_path)

    cid = log_catch(
        session_id=sid,
        lake_name="Linear",
        swim_name="Oxlease",
        carp_type="Common",
        rod="Right",
        weight_grams=12500,
        caught_at="2026-06-12T10:30",
        swim_stint_id=stint_2_id,
        db_path=db_path,
    )

    updated_sess = update_session(sid, "Linear", "2026-06-12T07:00", end_time=None, notes="Edited live", db_path=db_path)
    assert updated_sess["notes"] == "Edited live"

    updated_stint = update_swim_stint(stint_2_id, "Oxlease Point", "2026-06-12T10:00", ended_at=None, db_path=db_path)
    assert updated_stint["swim_name"] == "Oxlease Point"

    updated_catch = update_catch(
        catch_id=cid,
        carp_type="Mirror",
        rod="Left",
        weight_grams=13000,
        swim_name="Oxlease Point",
        caught_at="2026-06-12T10:45",
        swim_stint_id=stint_2_id,
        db_path=db_path,
    )["catch"]
    assert updated_catch["carp_type"] == "Mirror"
    assert updated_catch["rod"] == "Left"

    delete_catch(cid, db_path=db_path)
    assert query_catches(session_id=sid, db_path=db_path) == []

    # Deleting active stint returns to previous stint (St Johns)
    stint_del = delete_swim_stint(stint_2_id, db_path=db_path)
    assert stint_del["was_active"] is True
    assert stint_del["restored_stint"]["id"] == stint_1["id"]
    assert get_active_session(db_path=db_path)["active_stint"]["swim_name"] == "St Johns"

    delete_session(sid, db_path=db_path)
    assert get_active_session(db_path=db_path) is None