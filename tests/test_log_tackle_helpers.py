"""Headless unit tests for Log tab Bait & Rig dropdown and catch-card helpers."""

from __future__ import annotations

from pathlib import Path

from src.database.db import (
    get_catch_by_id,
    get_known_baits,
    get_known_rigs,
    init_db,
    log_catch,
    start_session,
    update_catch,
)
from src.services.catch_service import (
    ADD_NEW_OPTION,
    NONE_OPTION,
    build_optional_select_options,
    format_bait_rig_caption,
    resolve_optional_select_value,
)


def test_build_optional_select_options_defaults_and_dedupes() -> None:
    options, idx = build_optional_select_options([])
    assert options == [NONE_OPTION, ADD_NEW_OPTION]
    assert idx == 0

    options, idx = build_optional_select_options(
        ["Sweetcorn", "Cell Boilie", "  cell boilie "],
        current_value="cell boilie",
    )
    assert options == [NONE_OPTION, "Cell Boilie", "Sweetcorn", ADD_NEW_OPTION]
    assert options[idx] == "Cell Boilie"

    # Injects a current_value not present in known_values
    options, idx = build_optional_select_options(["Sweetcorn"], current_value="Pink Pop-Up")
    assert options == [NONE_OPTION, "Pink Pop-Up", "Sweetcorn", ADD_NEW_OPTION]
    assert options[idx] == "Pink Pop-Up"


def test_resolve_optional_select_value_handles_none_known_and_custom() -> None:
    assert resolve_optional_select_value(NONE_OPTION) is None
    assert resolve_optional_select_value("Cell Boilie") == "Cell Boilie"
    assert resolve_optional_select_value(ADD_NEW_OPTION, "  Krill Wafter  ") == "Krill Wafter"
    assert resolve_optional_select_value(ADD_NEW_OPTION, "   ") is None


def test_format_bait_rig_caption() -> None:
    assert format_bait_rig_caption("Cell Boilie", "Ronnie Rig") == "Bait: Cell Boilie • Rig: Ronnie Rig"
    assert format_bait_rig_caption("Sweetcorn", None) == "Bait: Sweetcorn"
    assert format_bait_rig_caption("", "Blowback Rig") == "Rig: Blowback Rig"
    assert format_bait_rig_caption(None, "   ") is None


def test_log_and_edit_bait_rig_preserves_automated_fields(tmp_path: Path) -> None:
    db_path = tmp_path / "log_tackle.db"
    init_db(db_path)
    session_id = start_session("Pit 2", "The Point", "2026-06-05T18:00", db_path=db_path)

    bait_val = resolve_optional_select_value(ADD_NEW_OPTION, "  Cell Boilie ")
    rig_val = resolve_optional_select_value(ADD_NEW_OPTION, "Ronnie Rig")

    catch_id = log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11200,
        caught_at="2026-06-05T20:15",
        db_path=db_path,
        bait=bait_val,
        rig=rig_val,
        air_pressure_hpa=1009.5,
        moonrise_at="2026-06-05T19:45:00Z",
    )

    assert get_known_baits(db_path=db_path) == ["Cell Boilie"]
    assert get_known_rigs(db_path=db_path) == ["Ronnie Rig"]

    # Simulate inline edit changing bait to a new custom value and clearing rig
    new_bait = resolve_optional_select_value(ADD_NEW_OPTION, "Pink Pop-Up")
    new_rig = resolve_optional_select_value(NONE_OPTION)
    update_catch(
        catch_id=catch_id,
        carp_type="Mirror",
        rod="Left",
        weight_grams=11200,
        swim_name="The Point",
        caught_at="2026-06-05T20:15",
        db_path=db_path,
        bait=new_bait,
        rig=new_rig,
    )

    saved = get_catch_by_id(catch_id, db_path=db_path)
    assert saved is not None
    assert saved["bait"] == "Pink Pop-Up"
    assert saved["rig"] is None
    assert saved["air_pressure_hpa"] == 1009.5
    assert saved["moonrise_at"] == "2026-06-05T19:45:00Z"