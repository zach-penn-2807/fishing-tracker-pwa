"""Headless unit tests for src/utils/analytics_charts.py."""

from __future__ import annotations

import plotly.graph_objects as go

from src.utils.analytics import build_analytics_snapshot
from src.utils.analytics_charts import (
    build_bait_rig_heatmap,
    build_category_bar_chart,
    build_hourly_bites_chart,
    build_pb_progression_chart,
    build_swim_efficiency_chart,
    build_weight_distribution_chart,
)


def _sample_snapshot():
    sessions = [
        {
            "id": 1,
            "lake_name": "Pit 2",
            "start_time": "2026-07-10T12:00:00Z",
            "end_time": "2026-07-11T12:00:00Z",
        }
    ]
    stints = [
        {
            "id": 10,
            "session_id": 1,
            "lake_name": "Pit 2",
            "swim_name": "The Point",
            "started_at": "2026-07-10T12:00:00Z",
            "ended_at": "2026-07-11T00:00:00Z",
        },
        {
            "id": 11,
            "session_id": 1,
            "lake_name": "Pit 2",
            "swim_name": "The Reeds",
            "started_at": "2026-07-11T00:00:00Z",
            "ended_at": "2026-07-11T12:00:00Z",
        },
    ]
    catches = [
        {
            "id": 100,
            "session_id": 1,
            "swim_stint_id": 10,
            "lake_name": "Pit 2",
            "swim_name": "The Point",
            "carp_type": "Mirror",
            "rod": "Left",
            "weight_grams": 10000,
            "caught_at": "2026-07-10T15:00:00Z",
            "moon_phase": "Full Moon",
            "bait": "Cell 15mm",
            "rig": "Spinner Rig",
            "pressure_trend": "Falling",
            "wind_direction": "SW",
        },
        {
            "id": 101,
            "session_id": 1,
            "swim_stint_id": 10,
            "lake_name": "Pit 2",
            "swim_name": "The Point",
            "carp_type": "Common",
            "rod": "Right",
            "weight_grams": 13608,
            "caught_at": "2026-07-10T21:00:00Z",
            "moon_phase": "Full Moon",
            "bait": "Cell 15mm",
            "rig": "Blowback",
            "pressure_trend": "Steady",
            "wind_direction": "W",
        },
    ]
    return build_analytics_snapshot(sessions, stints, catches, lake_name="Pit 2")


def test_empty_snapshot_charts_render_clean_placeholders() -> None:
    empty = build_analytics_snapshot([], [], [])

    figures = [
        build_pb_progression_chart(empty.pb_progression, primary_unit="lb"),
        build_hourly_bites_chart(empty.hourly_bites_uk),
        build_weight_distribution_chart(empty.weight_grams_list, primary_unit="kg"),
        build_swim_efficiency_chart(empty.swim_efficiency, primary_unit="lb"),
        build_category_bar_chart(empty.bait_leaderboard, title="Top Baits"),
        build_bait_rig_heatmap(empty.bait_rig_matrix, primary_unit="lb"),
    ]

    for fig in figures:
        assert isinstance(fig, go.Figure)
        assert len(fig.data) == 0
        assert len(fig.layout.annotations) == 1
        assert fig.layout.dragmode is False


def test_populated_charts_unit_switching_and_structure() -> None:
    snap = _sample_snapshot()

    pb_lb = build_pb_progression_chart(snap.pb_progression, primary_unit="lb")
    pb_kg = build_pb_progression_chart(snap.pb_progression, primary_unit="kg")
    assert len(pb_lb.data) == 1
    assert pb_lb.layout.yaxis.title.text == "Weight (lb)"
    assert pb_kg.layout.yaxis.title.text == "Weight (kg)"
    assert list(pb_kg.data[0].y) == [10.0, 13.61]
    assert "30 lb 0 oz" in pb_lb.data[0].text[1]
    assert pb_lb.layout.dragmode is False

    hourly = build_hourly_bites_chart(snap.hourly_bites_uk)
    assert len(hourly.data) == 1
    assert len(hourly.data[0].x) == 24
    assert hourly.data[0].x[0] == "00:00"
    assert sum(hourly.data[0].y) == 2

    hist_kg = build_weight_distribution_chart(snap.weight_grams_list, primary_unit="kg")
    assert len(hist_kg.data) == 1
    assert hist_kg.layout.xaxis.title.text == "Weight (kg)"

    swims = build_swim_efficiency_chart(snap.swim_efficiency, primary_unit="lb")
    assert len(swims.data) == 1
    assert set(swims.data[0].y) == {"The Point", "The Reeds"}

    pressure = build_category_bar_chart(
        snap.pressure_trend_breakdown,
        title="Pressure Trend",
        horizontal=False,
    )
    assert len(pressure.data) == 1
    assert "Falling" in pressure.data[0].x

    heatmap = build_bait_rig_heatmap(snap.bait_rig_matrix, primary_unit="kg")
    assert len(heatmap.data) == 1
    assert list(heatmap.data[0].y) == ["Cell 15mm"]
    assert set(heatmap.data[0].x) == {"Spinner Rig", "Blowback"}