"""Headless unit tests for src/services/analytics_service.py pure helpers."""

from __future__ import annotations

from pathlib import Path

from src.database.db import end_session, init_db, log_catch, start_session
from src.services.analytics_service import (
    ALL_LAKES_OPTION,
    build_analytics_lake_options,
    format_effort_kpis,
    load_analytics_snapshot,
    resolve_selected_lake_scope,
)
from src.utils.analytics import EffortSummary


def test_lake_scope_options_and_resolution() -> None:
    assert build_analytics_lake_options(["Linear", "Pit 2"]) == [
        ALL_LAKES_OPTION,
        "Linear",
        "Pit 2",
    ]
    assert resolve_selected_lake_scope(ALL_LAKES_OPTION) is None
    assert resolve_selected_lake_scope(None) is None
    assert resolve_selected_lake_scope("Pit 2") == "Pit 2"


def test_format_effort_kpis_empty_and_unit_switching() -> None:
    empty = EffortSummary(
        total_catches=0,
        mirror_count=0,
        common_count=0,
        personal_best_grams=0,
        average_weight_grams=0,
        total_sessions=0,
        closed_sessions=0,
        open_sessions_excluded=0,
        blank_sessions=0,
        blank_rate_pct=None,
        total_hours_fished=0.0,
        closed_session_catches=0,
        hours_per_fish=None,
    )
    empty_kpis = format_effort_kpis(empty, primary_unit="lb")
    assert empty_kpis["total_catches"] == "0"
    assert empty_kpis["total_hours_fished"] == "—"
    assert empty_kpis["hours_per_fish"] == "—"
    assert empty_kpis["blank_rate_pct"] == "—"
    assert empty_kpis["personal_best"] == "—"
    assert empty_kpis["open_sessions_note"] == ""

    populated = EffortSummary(
        total_catches=3,
        mirror_count=2,
        common_count=1,
        personal_best_grams=13608,
        average_weight_grams=10000,
        total_sessions=3,
        closed_sessions=2,
        open_sessions_excluded=1,
        blank_sessions=1,
        blank_rate_pct=50.0,
        total_hours_fished=36.0,
        closed_session_catches=2,
        hours_per_fish=18.0,
    )
    lb_kpis = format_effort_kpis(populated, primary_unit="lb")
    kg_kpis = format_effort_kpis(populated, primary_unit="kg")

    assert lb_kpis["personal_best"] == "30 lb 0 oz"
    assert kg_kpis["personal_best"] == "13.61 kg"
    assert lb_kpis["total_hours_fished"] == "36.0h"
    assert lb_kpis["hours_per_fish"] == "18.0h"
    assert lb_kpis["blank_rate_pct"] == "50.0%"
    assert lb_kpis["open_sessions_note"].startswith("1 active session is excluded")


def test_load_analytics_snapshot_reads_db_cleanly(tmp_path: Path) -> None:
    db_file = tmp_path / "tab_analytics.db"
    init_db(db_file)

    s1 = start_session("Pit 2", "The Point", start_time="2026-07-10T08:00:00Z", db_path=db_file)
    log_catch(
        s1, "Pit 2", "The Point", "Mirror", "Left", 11000,
        caught_at="2026-07-10T10:00:00Z", bait="Cell 15mm", rig="Spinner Rig", db_path=db_file,
    )
    end_session(s1, end_time="2026-07-10T20:00:00Z", db_path=db_file)

    snap_all = load_analytics_snapshot(lake_name=None, db_path=db_file)
    snap_pit2 = load_analytics_snapshot(lake_name="Pit 2", db_path=db_file)

    assert snap_all.lake_scope is None
    assert snap_all.summary.total_hours_fished == 12.0
    assert snap_all.summary.hours_per_fish == 12.0
    assert snap_pit2.lake_scope == "Pit 2"
    assert snap_pit2.summary.total_catches == 1