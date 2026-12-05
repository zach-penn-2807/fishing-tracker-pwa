from __future__ import annotations

from pathlib import Path
import pytest

from src.database.db import (
    delete_catch,
    delete_session,
    delete_swim_stint,
    get_active_session,
    get_catch_by_id,
    get_session_by_id,
    get_session_stints,
    get_stint_by_id,
    init_db,
    log_catch,
    start_session,
    switch_swim,
    update_catch,
    update_session,
    update_swim_stint,
)
from src.ui.formatting import lb_oz_to_grams


def test_update_and_delete_catch_with_moon_and_stint_mismatch(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)

    session_id = start_session(
        lake_name="Pit 2",
        starting_swim="Swim 1",
        start_time="2026-06-01T08:00",
        db_path=db_path,
    )
    stints = get_session_stints(session_id, db_path=db_path)
    stint_1_id = stints[0]["id"]

    stint_2_id = switch_swim(
        session_id=session_id,
        new_swim_name="Swim 2",
        switched_at="2026-06-01T12:00",
        db_path=db_path,
    )

    catch_id = log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="Swim 2",
        carp_type="Mirror",
        rod="Left",
        weight_grams=lb_oz_to_grams(14, 4),
        caught_at="2026-06-01T13:15",
        swim_stint_id=stint_2_id,
        moon_illumination_pct=1.0,
        moon_phase="New Moon",
        notes="Initial note",
        db_path=db_path,
    )

    result = update_catch(
        catch_id=catch_id,
        carp_type="Common",
        rod="Right",
        weight_grams=lb_oz_to_grams(16, 8),
        swim_name="Swim 2",
        caught_at="2026-06-01T09:30",
        description="Dark common",
        notes="Updated note",
        db_path=db_path,
    )

    updated = result["catch"]
    assert updated["carp_type"] == "Common"
    assert updated["rod"] == "Right"
    assert updated["weight_grams"] == lb_oz_to_grams(16, 8)
    assert updated["caught_at"] == "2026-06-01T09:30"
    assert updated["description"] == "Dark common"
    assert updated["notes"] == "Updated note"
    assert updated["moon_phase"] != "New Moon" or updated["moon_illumination_pct"] != 1.0
    assert result["stint_mismatch"] is not None
    assert result["stint_mismatch"]["id"] == stint_1_id

    delete_catch(catch_id, db_path=db_path)
    assert get_catch_by_id(catch_id, db_path=db_path) is None


def test_delete_active_stint_returns_to_previous_stint(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)

    session_id = start_session(
        lake_name="Bluebell",
        starting_swim="Swim A",
        start_time="2026-06-02T07:00",
        db_path=db_path,
    )
    first_stint_id = get_session_stints(session_id, db_path=db_path)[0]["id"]

    second_stint_id = switch_swim(
        session_id=session_id,
        new_swim_name="Swim B",
        switched_at="2026-06-02T11:00",
        db_path=db_path,
    )
    log_catch(
        session_id=session_id,
        lake_name="Bluebell",
        swim_name="Swim B",
        carp_type="Mirror",
        rod="Middle",
        weight_grams=9000,
        caught_at="2026-06-02T11:30",
        swim_stint_id=second_stint_id,
        db_path=db_path,
    )

    delete_result = delete_swim_stint(second_stint_id, db_path=db_path)
    assert delete_result["was_active"] is True
    assert delete_result["catches_deleted"] == 1
    assert delete_result["restored_stint"] is not None
    assert delete_result["restored_stint"]["id"] == first_stint_id

    active = get_active_session(db_path=db_path)
    assert active is not None
    assert active["active_stint"] is not None
    assert active["active_stint"]["id"] == first_stint_id
    assert active["active_stint"]["ended_at"] is None


def test_update_and_delete_session_and_stint(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    init_db(db_path)

    session_id = start_session(
        lake_name="Old Lake",
        starting_swim="Point",
        start_time="2026-06-03T06:00",
        notes="Old notes",
        db_path=db_path,
    )
    stints = get_session_stints(session_id, db_path=db_path)
    stint_id = stints[0]["id"]

    updated_stint = update_swim_stint(
        stint_id=stint_id,
        swim_name="Far Bank",
        started_at="2026-06-03T06:30",
        ended_at=None,
        db_path=db_path,
    )
    assert updated_stint["swim_name"] == "Far Bank"
    assert updated_stint["started_at"] == "2026-06-03T06:30"

    updated_session = update_session(
        session_id=session_id,
        lake_name="New Lake",
        start_time="2026-06-03T06:30",
        end_time=None,
        notes="Edited active session notes",
        db_path=db_path,
    )
    assert updated_session["lake_name"] == "New Lake"
    assert updated_session["notes"] == "Edited active session notes"

    log_catch(
        session_id=session_id,
        lake_name="New Lake",
        swim_name="Far Bank",
        carp_type="Common",
        rod="Left",
        weight_grams=11000,
        caught_at="2026-06-03T07:15",
        swim_stint_id=stint_id,
        db_path=db_path,
    )

    deleted_counts = delete_session(session_id, db_path=db_path)
    assert deleted_counts == {"sessions": 1, "swim_stints": 1, "catches": 1}
    assert get_session_by_id(session_id, db_path=db_path) is None
    assert get_stint_by_id(stint_id, db_path=db_path) is None