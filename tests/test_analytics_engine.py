"""Headless unit tests for db.get_all_swim_stints and src/utils/analytics.py."""

from __future__ import annotations

from pathlib import Path

from src.database.db import (
    end_session,
    get_all_sessions,
    get_all_swim_stints,
    init_db,
    log_catch,
    query_catches,
    start_session,
    switch_swim,
)
from src.utils.analytics import (
    UNSPECIFIED_LABEL,
    build_analytics_snapshot,
    duration_hours,
    uk_local_hour,
)


def test_duration_hours_option_b_and_uk_local_hour_dst() -> None:
    # Option B: open intervals return None; closed intervals clamp at >= 0.0
    assert duration_hours("2026-05-10T10:00:00Z", None) is None
    assert duration_hours("2026-05-10T10:00:00Z", "2026-05-10T22:30:00Z") == 12.5
    assert duration_hours("2026-05-10T12:00:00Z", "2026-05-10T10:00:00Z") == 0.0

    # Winter (GMT = UTC+0) vs Summer (BST = UTC+1)
    assert uk_local_hour("2026-01-15T04:30:00Z") == 4
    assert uk_local_hour("2026-07-15T23:30:00Z") == 0  # 23:30 UTC -> 00:30 BST next day
    assert uk_local_hour("2026-07-15T04:30:00Z") == 5


def test_empty_dataset_returns_safe_zero_snapshot() -> None:
    snap = build_analytics_snapshot([], [], [])
    assert snap.summary.total_catches == 0
    assert snap.summary.total_sessions == 0
    assert snap.summary.closed_sessions == 0
    assert snap.summary.open_sessions_excluded == 0
    assert snap.summary.blank_rate_pct is None
    assert snap.summary.hours_per_fish is None
    assert snap.pb_progression == ()
    assert len(snap.hourly_bites_uk) == 24
    assert all(bucket.catches == 0 for bucket in snap.hourly_bites_uk)
    assert snap.swim_efficiency == ()
    assert snap.bait_rig_matrix == ()


def test_effort_kpis_swim_efficiency_and_option_b_exclusion(tmp_path: Path) -> None:
    db_file = tmp_path / "analytics.db"
    init_db(db_file)

    # Session 1 (closed, 24h total): Point (12h, 2 catches) -> Reeds (12h, 0 catches / blank swim)
    s1 = start_session("Pit 2", "The Point", start_time="2026-07-10T12:00:00Z", db_path=db_file)
    stints_s1_before = get_all_swim_stints(lake_name="Pit 2", db_path=db_file)
    point_stint_id = stints_s1_before[0]["id"]
    log_catch(
        s1, "Pit 2", "The Point", "Mirror", "Left", 10000,
        caught_at="2026-07-10T15:00:00Z", swim_stint_id=point_stint_id,
        bait="Cell 15mm", rig="Spinner Rig", pressure_trend="falling",
        wind_direction="sw", db_path=db_file,
    )
    log_catch(
        s1, "Pit 2", "The Point", "Common", "Right", 12500,
        caught_at="2026-07-10T22:00:00Z", swim_stint_id=point_stint_id,
        bait="cell 15mm", rig="Spinner Rig", pressure_trend="Falling",
        wind_direction="SW", db_path=db_file,
    )
    switch_swim(s1, "The Reeds", switched_at="2026-07-11T00:00:00Z", db_path=db_file)
    end_session(s1, end_time="2026-07-11T12:00:00Z", db_path=db_file)

    # Session 2 (closed, 12h blank session)
    s2 = start_session("Pit 2", "The Reeds", start_time="2026-07-12T06:00:00Z", db_path=db_file)
    end_session(s2, end_time="2026-07-12T18:00:00Z", db_path=db_file)

    # Session 3 (OPEN session with 1 catch — excluded from closed effort math!)
    s3 = start_session("Pit 2", "The Point", start_time="2026-07-15T06:00:00Z", db_path=db_file)
    open_stint_id = get_all_swim_stints(lake_name="Pit 2", db_path=db_file)[-1]["id"]
    log_catch(
        s3, "Pit 2", "The Point", "Mirror", "Middle", 14000,
        caught_at="2026-07-15T08:00:00Z", swim_stint_id=open_stint_id,
        bait=None, rig=None, pressure_trend=None, wind_direction=None, db_path=db_file,
    )

    sessions = get_all_sessions(db_path=db_file)
    stints = get_all_swim_stints(db_path=db_file)
    catches = query_catches(db_path=db_file)

    assert len(stints) == 4
    assert all(st["lake_name"] == "Pit 2" for st in stints)

    snap = build_analytics_snapshot(sessions, stints, catches, lake_name="Pit 2")
    summary = snap.summary

    # Overall catch metrics include all 3 catches (even the active-session PB)
    assert summary.total_catches == 3
    assert summary.mirror_count == 2
    assert summary.common_count == 1
    assert summary.personal_best_grams == 14000

    # Closed effort metrics exclude open session s3 (24h + 12h = 36h across 2 closed sessions, 2 closed catches)
    assert summary.total_sessions == 3
    assert summary.closed_sessions == 2
    assert summary.open_sessions_excluded == 1
    assert summary.blank_sessions == 1
    assert summary.blank_rate_pct == 50.0
    assert summary.total_hours_fished == 36.0
    assert summary.closed_session_catches == 2
    assert summary.hours_per_fish == 18.0

    # PB progression records 10000 -> 12500 -> 14000 chronologically
    assert [p.weight_grams for p in snap.pb_progression] == [10000, 12500, 14000]

    # UK local hour bucketing (July = BST = UTC+1): 15Z->16, 22Z->23, 08Z->09
    nonzero_hours = {b.hour: b.catches for b in snap.hourly_bites_uk if b.catches > 0}
    assert nonzero_hours == {9: 1, 16: 1, 23: 1}

    # Swim efficiency: Point has 3 total catches, 12h closed, 2 closed catches -> 6.0 h/fish; Reeds has 0 catches, 24h closed
    by_swim = {s.label: s for s in snap.swim_efficiency}
    assert by_swim["The Point"].catches == 3
    assert by_swim["The Point"].hours_fished == 12.0
    assert by_swim["The Point"].hours_per_fish == 6.0
    assert by_swim["The Reeds"].catches == 0
    assert by_swim["The Reeds"].hours_fished == 24.0
    assert by_swim["The Reeds"].hours_per_fish is None

    # Case-insensitive bait/rig grouping + Unspecified placed last + matrix excludes unspecified pairs
    assert [b.label for b in snap.bait_leaderboard] == ["Cell 15mm", UNSPECIFIED_LABEL]
    assert snap.bait_leaderboard[0].catches == 2
    assert len(snap.bait_rig_matrix) == 1
    assert snap.bait_rig_matrix[0].bait == "Cell 15mm"
    assert snap.bait_rig_matrix[0].rig == "Spinner Rig"
    assert snap.bait_rig_matrix[0].catches == 2

    # Weather normalization: "falling" & "Falling" merge; None -> Unspecified
    pressure_map = {p.label: p.catches for p in snap.pressure_trend_breakdown}
    assert pressure_map["Falling"] == 2
    assert pressure_map["Rising"] == 0
    assert pressure_map[UNSPECIFIED_LABEL] == 1

    wind_map = {w.label: w.catches for w in snap.wind_direction_breakdown}
    assert wind_map["SW"] == 2
    assert wind_map[UNSPECIFIED_LABEL] == 1


def test_lake_scope_filters_sessions_stints_and_catches(tmp_path: Path) -> None:
    db_file = tmp_path / "multi_lake.db"
    init_db(db_file)

    s1 = start_session("Pit 2", "Point", start_time="2026-01-10T08:00:00Z", db_path=db_file)
    log_catch(s1, "Pit 2", "Point", "Mirror", "Left", 9000, caught_at="2026-01-10T10:00:00Z", db_path=db_file)
    end_session(s1, end_time="2026-01-10T18:00:00Z", db_path=db_file)

    s2 = start_session("Linear", "Stump", start_time="2026-01-12T08:00:00Z", db_path=db_file)
    end_session(s2, end_time="2026-01-12T20:00:00Z", db_path=db_file)

    sessions = get_all_sessions(db_path=db_file)
    stints = get_all_swim_stints(db_path=db_file)
    catches = query_catches(db_path=db_file)

    pit2 = build_analytics_snapshot(sessions, stints, catches, lake_name="Pit 2")
    linear = build_analytics_snapshot(sessions, stints, catches, lake_name="Linear")

    assert pit2.summary.total_hours_fished == 10.0
    assert pit2.summary.blank_sessions == 0
    assert linear.summary.total_hours_fished == 12.0
    assert linear.summary.blank_sessions == 1
    assert linear.summary.blank_rate_pct == 100.0
    assert linear.summary.hours_per_fish is None