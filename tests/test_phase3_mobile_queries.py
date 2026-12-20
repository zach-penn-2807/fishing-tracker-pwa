"""Headless unit tests for Frontend Migration Phase 3 (mobile queries, structured payloads & dates)."""

from __future__ import annotations

import inspect
import json
from datetime import date, time
from pathlib import Path

import pytest

from src.database.db import (
    count_catches,
    count_sessions,
    end_session,
    get_all_sessions,
    init_db,
    log_catch,
    query_catches,
    start_session,
    switch_swim,
)
from src.ui.log_tab import (
    _combine_date_and_time,
    _render_log_catch_editor,
    render_log_tab,
)
from src.utils import nlq_engine
from src.utils.nlq import (
    GeminiConfig,
    NLQQuerySpec,
    NLQVocabulary,
    clear_nlq_cache,
    translate_question,
)
from src.utils.nlq_engine import (
    NLQ_PRESETS,
    ask_logbook,
    execute_nlq_spec,
    run_nlq_preset,
)
from src.utils.offline_sync import sync_offline_queue
from src.utils.weather import CatchEnvironment


def _seed_mobile_query_fixture(db_path: Path) -> dict[str, int]:
    """Create 3 sessions across 2 lakes with multi-stint, photo, blank, and weight variety."""
    init_db(db_path, force=True)

    # Session 1 (Pit 2, oldest): 3 stints across 2 distinct swims (Point -> Willows -> Point), 3 catches, 2 photos
    s1 = start_session("Pit 2", "The Point", start_time="2026-05-01T18:00", db_path=db_path)
    switch_swim(s1, "Willows", switched_at="2026-05-02T08:00", db_path=db_path)
    switch_swim(s1, "The Point", switched_at="2026-05-02T14:00", db_path=db_path)
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        13608,
        caught_at="2026-05-01T21:00",
        db_path=db_path,
        photo_key="live/catches/p1.webp",
    )
    log_catch(
        s1,
        "Pit 2",
        "Willows",
        "Common",
        "Middle",
        9072,
        caught_at="2026-05-02T09:30",
        db_path=db_path,
        photo_key="   ",  # Blank whitespace should NOT count as a photo
    )
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Right",
        15876,
        caught_at="2026-05-02T16:15",
        db_path=db_path,
        photo_key="live/catches/p2.webp",
    )
    end_session(s1, end_time="2026-05-02T18:00", db_path=db_path)

    # Session 2 (Pit 2, middle): blank session, 1 swim stint, 0 catches
    s2 = start_session("Pit 2", "Reeds", start_time="2026-05-10T07:00", db_path=db_path)
    end_session(s2, end_time="2026-05-10T17:00", db_path=db_path)

    # Session 3 (North Lake, newest): 1 stint, 1 catch with no photo
    s3 = start_session("North Lake", "Bay", start_time="2026-05-20T06:00", db_path=db_path)
    log_catch(
        s3,
        "North Lake",
        "Bay",
        "Common",
        "Left",
        11340,
        caught_at="2026-05-20T11:00",
        db_path=db_path,
        photo_key=None,
    )
    end_session(s3, end_time="2026-05-20T18:00", db_path=db_path)

    return {"s1": s1, "s2": s2, "s3": s3}


def test_get_all_sessions_enriched_projections_and_pagination(tmp_path: Path) -> None:
    db_path = tmp_path / "sessions_proj.db"
    ids = _seed_mobile_query_fixture(db_path)

    # Full list newest first, verifying zero Cartesian inflation across 3 stints x 3 catches
    all_sessions = get_all_sessions(db_path=db_path)
    assert [s["id"] for s in all_sessions] == [ids["s3"], ids["s2"], ids["s1"]]
    assert count_sessions(db_path=db_path) == 3

    s3, s2, s1 = all_sessions

    # Session 1: 3 catches, 2 Mirror, 1 Common, PB 15876g, 2 real photos, 2 distinct swims (not 3 stints)
    assert s1["total_catches"] == 3
    assert s1["mirror_count"] == 2
    assert s1["common_count"] == 1
    assert s1["pb_weight_grams"] == 15876
    assert s1["photo_count"] == 2
    assert s1["swims_fished"] == 2

    # Session 2: blank session -> integer 0 counts and pb_weight_grams=None
    assert s2["total_catches"] == 0
    assert s2["mirror_count"] == 0
    assert s2["common_count"] == 0
    assert s2["pb_weight_grams"] is None
    assert s2["photo_count"] == 0
    assert s2["swims_fished"] == 1

    # Session 3: 1 catch, no photo
    assert s3["total_catches"] == 1
    assert s3["pb_weight_grams"] == 11340
    assert s3["photo_count"] == 0
    assert s3["swims_fished"] == 1

    # Case-insensitive lake_name filter + count_sessions parity
    pit2_sessions = get_all_sessions(db_path=db_path, lake_name="  pit 2 ")
    assert [s["id"] for s in pit2_sessions] == [ids["s2"], ids["s1"]]
    assert count_sessions(lake_name="pit 2", db_path=db_path) == 2

    # Pagination (limit/offset + offset without limit)
    page1 = get_all_sessions(db_path=db_path, limit=2, offset=0)
    page2 = get_all_sessions(db_path=db_path, limit=2, offset=2)
    tail = get_all_sessions(db_path=db_path, offset=1)
    assert [s["id"] for s in page1] == [ids["s3"], ids["s2"]]
    assert [s["id"] for s in page2] == [ids["s1"]]
    assert [s["id"] for s in tail] == [ids["s2"], ids["s1"]]

    # Validation guards
    with pytest.raises(ValueError, match="limit"):
        get_all_sessions(db_path=db_path, limit=-1)
    with pytest.raises(ValueError, match="offset"):
        get_all_sessions(db_path=db_path, offset=-1)
    with pytest.raises(ValueError, match="limit"):
        get_all_sessions(db_path=db_path, limit=True)  # type: ignore[arg-type]


def test_query_catches_has_photo_sorting_pagination_and_count(tmp_path: Path) -> None:
    db_path = tmp_path / "catches_proj.db"
    _seed_mobile_query_fixture(db_path)

    # Photo gallery filter (True / False / None) + matching count_catches
    with_photos = query_catches(db_path=db_path, has_photo=True, sort_by="weight_desc")
    assert [c["weight_grams"] for c in with_photos] == [15876, 13608]
    assert count_catches(db_path=db_path, has_photo=True) == 2

    without_photos = query_catches(db_path=db_path, has_photo=False, sort_by="caught_at_asc")
    assert [c["weight_grams"] for c in without_photos] == [9072, 11340]
    assert count_catches(db_path=db_path, has_photo=False) == 2

    # Sorting: caught_at_desc (default), caught_at_asc, weight_desc
    desc = query_catches(db_path=db_path)
    asc = query_catches(db_path=db_path, sort_by="caught_at_asc")
    heaviest = query_catches(db_path=db_path, sort_by="weight_desc")
    assert [c["weight_grams"] for c in desc] == [11340, 15876, 9072, 13608]
    assert [c["weight_grams"] for c in asc] == [13608, 9072, 15876, 11340]
    assert [c["weight_grams"] for c in heaviest] == [15876, 13608, 11340, 9072]

    # Pagination on top heaviest catches
    top_2 = query_catches(db_path=db_path, sort_by="weight_desc", limit=2, offset=0)
    next_2 = query_catches(db_path=db_path, sort_by="weight_desc", limit=2, offset=2)
    assert [c["weight_grams"] for c in top_2] == [15876, 13608]
    assert [c["weight_grams"] for c in next_2] == [11340, 9072]
    assert count_catches(db_path=db_path) == 4
    assert count_catches(db_path=db_path, lake_name="pit 2", min_grams=10000, inclusive_weight=True) == 2

    # Invalid sort_by / negative pagination
    with pytest.raises(ValueError, match="sort_by"):
        query_catches(db_path=db_path, sort_by="invalid_col")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="limit"):
        query_catches(db_path=db_path, limit=-5)
    with pytest.raises(ValueError, match="offset"):
        query_catches(db_path=db_path, offset=-1)


def _seed_nlq_structured_fixture(db_path: Path) -> None:
    init_db(db_path, force=True)
    s1 = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        9072,
        caught_at="2026-05-11T04:15:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="SW",
    )
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Middle",
        13608,
        caught_at="2026-05-11T09:30:00Z",
        db_path=db_path,
        bait="Krill Pop-Up",
        rig="Blowback",
        pressure_trend="Rising",
        wind_direction="NE",
    )
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Common",
        "Right",
        7257,
        caught_at="2026-05-11T10:15:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="SW",
    )
    end_session(s1, end_time="2026-05-12T10:00:00Z", db_path=db_path)

    s2 = start_session("Pit 2", "Willows", start_time="2026-05-15T18:00:00Z", db_path=db_path)
    end_session(s2, end_time="2026-05-16T18:00:00Z", db_path=db_path)


def test_nlq_include_figure_false_skips_plotly_and_emits_structured_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_nlq_cache()
    db_path = tmp_path / "nlq_struct.db"
    _seed_nlq_structured_fixture(db_path)

    def _forbid_figure(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("Plotly figure builder must not run when include_figure=False")

    monkeypatch.setattr(nlq_engine, "_build_recommended_figure", _forbid_figure)

    # All 5 local presets produce JSON-serializable chart_data & headline_stats with figure=None
    for preset in NLQ_PRESETS:
        res = run_nlq_preset(preset.id, db_path=db_path, include_figure=False)
        assert res.figure is None
        assert res.chart_kind == preset.spec.recommended_chart
        assert res.chart_data is not None
        assert res.headline_stats is not None
        # Confirm 100% pure JSON serializability
        json.dumps(res.chart_data)
        json.dumps(res.headline_stats)

    # Sort-metric ranking applies to structured bait_leaderboard chart_data & winner
    bait_max = execute_nlq_spec(
        NLQQuerySpec(
            aggregation_intent="leaderboard_bait",
            sort_metric="max_weight",
            recommended_chart="bait_leaderboard",
        ),
        db_path=db_path,
        include_figure=False,
    )
    assert bait_max.figure is None
    assert bait_max.chart_kind == "bait_leaderboard"
    assert bait_max.chart_data is not None
    assert bait_max.chart_data["items"][0]["label"] == "Krill Pop-Up"
    assert bait_max.chart_data["items"][0]["max_grams"] == 13608
    assert bait_max.headline_stats is not None
    assert bait_max.headline_stats["winner"]["label"] == "Krill Pop-Up"
    assert bait_max.headline_stats["effort_safe"] is True
    assert bait_max.headline_stats["total_hours_fished"] is not None
    assert bait_max.headline_stats["hours_per_fish"] is not None

    # Effort Math Trap: catch-level filter zeroes out effort KPIs in headline_stats
    filtered = execute_nlq_spec(
        NLQQuerySpec(
            bait="Mainline Cell 15mm",
            aggregation_intent="pb_progression",
            recommended_chart="pb_progression",
        ),
        db_path=db_path,
        include_figure=False,
    )
    assert filtered.effort_safe is False
    assert filtered.chart_kind == "pb_progression"
    assert filtered.chart_data is not None
    assert len(filtered.chart_data["points"]) == 1
    assert filtered.headline_stats is not None
    assert filtered.headline_stats["pb_grams"] == 9072
    assert filtered.headline_stats["total_hours_fished"] is None
    assert filtered.headline_stats["hours_per_fish"] is None
    assert filtered.headline_stats["blank_rate_pct"] is None

    # recommended_chart="none" and zero-match produce chart_kind=None, chart_data=None
    no_chart = execute_nlq_spec(
        NLQQuerySpec(aggregation_intent="summary", recommended_chart="none"),
        db_path=db_path,
        include_figure=False,
    )
    assert no_chart.chart_kind is None
    assert no_chart.chart_data is None
    assert no_chart.headline_stats is not None
    assert no_chart.headline_stats["total_catches"] == 3

    zero_match = execute_nlq_spec(
        NLQQuerySpec(wind_direction="N", aggregation_intent="summary"),
        db_path=db_path,
        include_figure=False,
    )
    assert zero_match.chart_kind is None
    assert zero_match.chart_data is None
    assert zero_match.headline_stats is not None
    assert zero_match.headline_stats["total_catches"] == 0
    assert zero_match.headline_stats["pb_grams"] is None
    assert zero_match.headline_stats["winner"] is None

    # ask_logbook forwards include_figure=False end-to-end
    ai_res = ask_logbook(
        "Show my biggest mirrors",
        db_path=db_path,
        scope_id="phase3_nlq",
        config=GeminiConfig(api_key="fake-key"),
        today_uk="2026-12-20",
        include_figure=False,
        llm_caller=lambda *_a: {
            "is_supported": True,
            "carp_type": "Mirror",
            "aggregation_intent": "top_catches",
            "sort_metric": "max_weight",
            "limit": 5,
            "recommended_chart": "weight_distribution",
        },
    )
    assert ai_res.figure is None
    assert ai_res.chart_kind == "weight_distribution"
    assert ai_res.chart_data == {"weights_grams": [13608, 9072]}
    assert ai_res.headline_stats is not None
    assert ai_res.headline_stats["winner"]["weight_grams"] == 13608


def test_nlq_error_copy_is_layout_agnostic(tmp_path: Path) -> None:
    clear_nlq_cache()
    vocab = NLQVocabulary(scope_id="copy_test")
    cfg = GeminiConfig(api_key="fake-key")

    missing_cfg = translate_question("Best bait?", vocab, config=None)
    assert missing_cfg.error is not None
    assert "below" not in missing_cfg.error.lower()

    rate_limited = translate_question(
        "Best bait?",
        vocab,
        config=cfg,
        use_cache=False,
        llm_caller=lambda *_a: (_ for _ in ()).throw(RuntimeError("429 quota exceeded")),
    )
    assert rate_limited.error is not None
    assert "below" not in rate_limited.error.lower()

    generic_err = translate_question(
        "Best bait?",
        vocab,
        config=cfg,
        use_cache=False,
        llm_caller=lambda *_a: (_ for _ in ()).throw(RuntimeError("network unreachable")),
    )
    assert generic_err.error is not None
    assert "below" not in generic_err.error.lower()

    engine_missing_cfg = ask_logbook(
        "Best bait?",
        db_path=tmp_path / "unused.db",
        scope_id="copy_test",
        config=None,
    )
    assert engine_missing_cfg.error is not None
    assert "below" not in engine_missing_cfg.error.lower()


def test_offline_sync_attaches_structured_catch_metadata_across_outcomes(tmp_path: Path) -> None:
    db_path = tmp_path / "offline_struct.db"
    init_db(db_path, force=True)
    sid = start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)
    # Seed an existing catch so one queued event hits the 4-field duplicate guard
    log_catch(
        sid,
        "Pit 2",
        "The Point",
        "Common",
        "Right",
        9979,
        caught_at="2026-12-14T20:00",
        db_path=db_path,
    )

    queue = [
        {
            "event_id": "evt_switch",
            "type": "switch_swim",
            "timestamp": "2026-12-14T19:00",
            "swim_name": "Willows",
        },
        {
            "event_id": "evt_synced_catch",
            "type": "catch",
            "timestamp": "2026-12-14T19:30",
            "carp_type": "Mirror",
            "weight_grams": 12701,
            "rod": "Left",
        },
        {
            "event_id": "evt_dup_catch",
            "type": "catch",
            "timestamp": "2026-12-14T20:00",
            "carp_type": "Common",
            "weight_grams": 9979,
            "rod": "Right",
        },
        {
            "event_id": "evt_fail_runtime",
            "type": "catch",
            "timestamp": "2026-12-14T20:30",
            "carp_type": "Mirror",
            "weight_grams": 0,  # Invalid non-positive weight -> weight_grams=None on failure
            "rod": "Middle",
        },
        {
            "event_id": "evt_fail_early_ts",
            "type": "catch",
            "timestamp": "not-a-timestamp",
            "carp_type": "Common",
            "weight_grams": 11340,
            "rod": "Left",
        },
    ]

    report = sync_offline_queue(
        queue,
        db_path=db_path,
        enrich_fn=lambda *_a, **_kw: CatchEnvironment(),
    )

    assert report.synced_count == 2
    assert report.duplicate_count == 1
    assert report.failed_count == 2

    by_synced_id = {item.event_id: item for item in report.synced}
    # Non-catch event keeps structured catch fields as None
    assert by_synced_id["evt_switch"].carp_type is None
    assert by_synced_id["evt_switch"].weight_grams is None
    assert by_synced_id["evt_switch"].rod is None

    # Synced catch carries structured fields alongside backwards-compatible label
    synced_catch = by_synced_id["evt_synced_catch"]
    assert synced_catch.carp_type == "Mirror"
    assert synced_catch.weight_grams == 12701
    assert synced_catch.rod == "Left"
    assert "12701g" in synced_catch.label

    # Duplicate catch carries structured fields too
    dup_catch = report.skipped_duplicates[0]
    assert dup_catch.carp_type == "Common"
    assert dup_catch.weight_grams == 9979
    assert dup_catch.rod == "Right"

    # Failed catches carry best-effort structured metadata (None when weight_grams <= 0)
    by_failed_id = {item.event_id: item for item in report.failed}
    runtime_fail = by_failed_id["evt_fail_runtime"]
    assert runtime_fail.carp_type == "Mirror"
    assert runtime_fail.weight_grams is None
    assert runtime_fail.rod == "Middle"

    early_fail = by_failed_id["evt_fail_early_ts"]
    assert early_fail.carp_type == "Common"
    assert early_fail.weight_grams == 11340
    assert early_fail.rod == "Left"


def test_overnight_session_catch_date_preserved_in_log_tab() -> None:
    # Editing or logging a catch from yesterday preserves the chosen date + minute precision
    yesterday = date(2026, 5, 10)
    assert _combine_date_and_time(yesterday, time(23, 45, 59)) == "2026-05-10T23:45"

    # Regression guard: _render_log_catch_editor must preserve caught_dt.date() and never call _combine_today_time
    editor_src = inspect.getsource(_render_log_catch_editor)
    assert "_combine_today_time" not in editor_src
    assert "caught_dt.date()" in editor_src
    assert "_combine_date_and_time(" in editor_src

    # Regression guard: Log New Catch uses _combine_date_and_time with a Date of Catch picker
    log_tab_src = inspect.getsource(render_log_tab)
    assert 'key="log_new_catch_d"' in log_tab_src
    assert "caught_at_iso = _combine_date_and_time(" in log_tab_src

