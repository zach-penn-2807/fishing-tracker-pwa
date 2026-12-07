"""Headless unit tests for Sessions tab Bait & Rig inline edit and catch-card behavior."""

from __future__ import annotations

from pathlib import Path

from src.database.db import (
    end_session,
    get_catch_by_id,
    get_known_baits,
    get_known_rigs,
    init_db,
    log_catch,
    start_session,
    switch_swim,
    update_catch,
)
from src.ui.log_tab import ADD_NEW_OPTION, NONE_OPTION
from src.ui.sessions_tab import (
    build_optional_select_options,
    format_bait_rig_caption,
    resolve_optional_select_value,
)


def test_sessions_tab_tackle_helpers_and_caption() -> None:
    options, idx = build_optional_select_options(
        ["Cell Boilie", "Sweetcorn"],
        current_value="Sweetcorn",
    )
    assert options == [NONE_OPTION, "Cell Boilie", "Sweetcorn", ADD_NEW_OPTION]
    assert options[idx] == "Sweetcorn"
    assert resolve_optional_select_value(ADD_NEW_OPTION, "  Tigernut ") == "Tigernut"
    assert format_bait_rig_caption("Sweetcorn", "Blowback Rig") == "Bait: Sweetcorn • Rig: Blowback Rig"
    assert format_bait_rig_caption(None, None) is None


def test_historical_catch_edit_and_stint_reassignment_preserve_tackle_and_automated_fields(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "sessions_tackle.db"
    init_db(db_path)

    session_id = start_session("Pit 2", "The Point", "2026-06-10T18:00", db_path=db_path)
    stint2_id = switch_swim(session_id, "Snag Bay", "2026-06-11T06:00", db_path=db_path)
    end_session(session_id, "2026-06-11T12:00", db_path=db_path)

    catch_id = log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="Snag Bay",
        carp_type="Common",
        rod="Right",
        weight_grams=10400,
        caught_at="2026-06-11T08:00",
        swim_stint_id=stint2_id,
        db_path=db_path,
        bait="Cell Boilie",
        rig="Ronnie Rig",
        air_pressure_hpa=1014.0,
        pressure_trend="Steady",
        wind_direction="W",
        wind_speed_mph=9.0,
        temperature_c=17.5,
        photo_key="test/catches/demo.webp",
        moonrise_at="2026-06-10T21:00:00Z",
        moonset_at="2026-06-11T07:15:00Z",
    )

    # 1. Edit historical catch time into stint 1 + update bait and clear rig
    new_bait = resolve_optional_select_value(ADD_NEW_OPTION, "  Scopex Wafter ")
    new_rig = resolve_optional_select_value(NONE_OPTION)
    outcome = update_catch(
        catch_id=catch_id,
        carp_type="Common",
        rod="Right",
        weight_grams=10400,
        swim_name="Snag Bay",
        caught_at="2026-06-10T22:30",
        swim_stint_id=stint2_id,
        db_path=db_path,
        bait=new_bait,
        rig=new_rig,
    )

    assert outcome["stint_mismatch"] is not None
    matched_stint = outcome["stint_mismatch"]
    assert matched_stint["swim_name"] == "The Point"

    # 2. Simulate confirming stint reassignment (does not pass bait/rig or automated fields)
    reassigned = update_catch(
        catch_id=catch_id,
        carp_type=outcome["catch"]["carp_type"],
        rod=outcome["catch"]["rod"],
        weight_grams=int(outcome["catch"]["weight_grams"]),
        swim_name=matched_stint["swim_name"],
        caught_at=outcome["catch"]["caught_at"],
        swim_stint_id=int(matched_stint["id"]),
        db_path=db_path,
    )

    saved = get_catch_by_id(catch_id, db_path=db_path)
    assert saved is not None
    assert reassigned["stint_mismatch"] is None
    assert saved["swim_name"] == "The Point"
    assert saved["bait"] == "Scopex Wafter"
    assert saved["rig"] is None
    assert saved["air_pressure_hpa"] == 1014.0
    assert saved["pressure_trend"] == "Steady"
    assert saved["photo_key"] == "test/catches/demo.webp"
    assert saved["moonrise_at"] == "2026-06-10T21:00:00Z"
    assert saved["moonset_at"] == "2026-06-11T07:15:00Z"
    assert get_known_baits(db_path=db_path) == ["Scopex Wafter"]
    assert get_known_rigs(db_path=db_path) == []