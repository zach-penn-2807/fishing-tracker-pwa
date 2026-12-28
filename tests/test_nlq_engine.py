"""Headless unit tests for src/utils/nlq_engine.py execution, presets, and DB isolation."""

from __future__ import annotations

from pathlib import Path

from src.database.db import end_session, init_db, log_catch, start_session
from src.utils.nlq import GeminiConfig, NLQQuerySpec, clear_nlq_cache
from src.utils.nlq_engine import (
    NLQ_PRESETS,
    ask_logbook,
    execute_nlq_spec,
    run_nlq_preset,
    spec_weight_to_grams,
)


def _seed_sample_db(db_path: Path) -> None:
    init_db(db_path, force=True)

    # Closed session 1: 2 catches on Cell + 1 huge catch on Krill
    s1 = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        9072,  # Exact 20 lb 0 oz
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
        7257,  # 16 lb 0 oz
        caught_at="2026-05-11T04:40:00Z",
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
        "Right",
        13608,  # 30 lb 0 oz
        caught_at="2026-05-11T10:00:00Z",
        db_path=db_path,
        bait="Krill Pop-Up",
        rig="Blowback",
        pressure_trend="Rising",
        wind_direction="NE",
    )
    end_session(s1, end_time="2026-05-12T10:00:00Z", db_path=db_path)

    # Closed session 2: blank session (proves effort math works when unfiltered)
    s2 = start_session("Pit 2", "Willows", start_time="2026-05-20T18:00:00Z", db_path=db_path)
    end_session(s2, end_time="2026-05-21T18:00:00Z", db_path=db_path)


def test_all_five_presets_execute_offline_with_zero_api_calls(tmp_path: Path) -> None:
    db_path = tmp_path / "presets.db"
    _seed_sample_db(db_path)

    assert len(NLQ_PRESETS) == 5
    expected_ids = {
        "best_moon_phases",
        "top_swims",
        "biggest_5_mirrors",
        "best_bite_hours",
        "winning_bait_rig",
    }
    assert {p.id for p in NLQ_PRESETS} == expected_ids

    for preset in NLQ_PRESETS:
        res = run_nlq_preset(preset.id, db_path=db_path, primary_unit="lb")
        assert res.source == "preset"
        assert res.is_supported is True
        assert res.error is None
        assert res.answer
        assert res.chart_kind is not None
        assert res.chart_data is not None


def test_weight_conversion_and_inclusive_20lb_threshold(tmp_path: Path) -> None:
    db_path = tmp_path / "weights.db"
    _seed_sample_db(db_path)

    assert spec_weight_to_grams(20.0, "lb") == 9072
    assert spec_weight_to_grams(10.0, "kg") == 10000

    spec = NLQQuerySpec(
        carp_type="Mirror",
        min_weight_value=20.0,
        min_weight_unit="lb",
        aggregation_intent="top_catches",
        limit=5,
        recommended_chart="weight_distribution",
    )
    res = execute_nlq_spec(spec, db_path=db_path, primary_unit="lb")
    # Includes both the exact 20 lb (9072 g) and 30 lb (13608 g) mirrors
    assert res.total_matched == 2
    assert [c["weight_grams"] for c in res.matched_catches] == [13608, 9072]
    assert "Weight: ≥ 20 lb" in res.filter_pills


def test_sort_metric_distinguishes_most_catches_vs_biggest_fish(tmp_path: Path) -> None:
    db_path = tmp_path / "sort_metric.db"
    _seed_sample_db(db_path)

    most_catches_spec = NLQQuerySpec(
        aggregation_intent="leaderboard_bait",
        sort_metric="count",
        recommended_chart="bait_leaderboard",
    )
    res_count = execute_nlq_spec(most_catches_spec, db_path=db_path)
    assert "Mainline Cell 15mm" in res_count.answer

    biggest_fish_spec = NLQQuerySpec(
        aggregation_intent="leaderboard_bait",
        sort_metric="max_weight",
        recommended_chart="bait_leaderboard",
    )
    res_max = execute_nlq_spec(biggest_fish_spec, db_path=db_path)
    assert "Krill Pop-Up" in res_max.answer


def test_effort_math_trap_is_disabled_for_catch_level_filters(tmp_path: Path) -> None:
    db_path = tmp_path / "effort_guard.db"
    _seed_sample_db(db_path)

    unfiltered = execute_nlq_spec(NLQQuerySpec(aggregation_intent="summary"), db_path=db_path)
    assert unfiltered.effort_safe is True
    assert "h/fish" in unfiltered.answer

    bait_filtered = execute_nlq_spec(
        NLQQuerySpec(bait="Mainline Cell 15mm", aggregation_intent="summary"),
        db_path=db_path,
    )
    assert bait_filtered.effort_safe is False
    assert "h/fish" not in bait_filtered.answer


def test_db_isolation_nlq_never_reads_live_db_when_targeting_demo_db(tmp_path: Path) -> None:
    clear_nlq_cache()
    live_db = tmp_path / "live_secret.db"
    demo_db = tmp_path / "demo_sandbox.db"

    init_db(live_db, force=True)
    s_live = start_session("Secret Live Pit", "Secret Swim", start_time="2026-05-01T10:00:00Z", db_path=live_db)
    log_catch(
        s_live,
        "Secret Live Pit",
        "Secret Swim",
        "Mirror",
        "Left",
        18144,
        caught_at="2026-05-01T12:00:00Z",
        db_path=live_db,
        bait="Top Secret Boilie",
    )

    init_db(demo_db, force=True)
    s_demo = start_session("Demo Pool", "Demo Point", start_time="2026-05-02T10:00:00Z", db_path=demo_db)
    log_catch(
        s_demo,
        "Demo Pool",
        "Demo Point",
        "Common",
        "Right",
        6804,
        caught_at="2026-05-02T12:00:00Z",
        db_path=demo_db,
        bait="Demo Sweetcorn",
    )

    seen_prompts: list[str] = []

    def fake_caller(_cfg: GeminiConfig, _sys: str, user_prompt: str, _timeout: float) -> dict[str, object]:
        seen_prompts.append(user_prompt)
        return {"is_supported": True, "aggregation_intent": "summary", "recommended_chart": "weight_distribution"}

    res = ask_logbook(
        "Summarise my catches",
        db_path=demo_db,
        scope_id="demo_sandbox",
        config=GeminiConfig(api_key="fake-key"),
        llm_caller=fake_caller,
    )

    assert len(seen_prompts) == 1
    assert "Demo Pool" in seen_prompts[0]
    assert "Demo Sweetcorn" in seen_prompts[0]
    assert "Secret Live Pit" not in seen_prompts[0]
    assert "Top Secret Boilie" not in seen_prompts[0]
    assert res.total_matched == 1
    assert res.matched_catches[0]["lake_name"] == "Demo Pool"


def test_unsupported_zero_match_and_unit_switching(tmp_path: Path) -> None:
    db_path = tmp_path / "edge_cases.db"
    _seed_sample_db(db_path)

    unsupported = execute_nlq_spec(
        NLQQuerySpec(is_supported=False, unsupported_reason="Fishing questions only."),
        db_path=db_path,
    )
    assert unsupported.is_supported is False
    assert unsupported.chart_kind is None
    assert unsupported.chart_data is None
    assert "Fishing questions only" in unsupported.answer

    zero_match = execute_nlq_spec(
        NLQQuerySpec(wind_direction="N", aggregation_intent="summary"),
        db_path=db_path,
    )
    assert zero_match.total_matched == 0
    assert zero_match.chart_kind is None
    assert zero_match.chart_data is None
    assert "Wind: N" in zero_match.answer

    spec = NLQQuerySpec(aggregation_intent="summary")
    res_lb = execute_nlq_spec(spec, db_path=db_path, primary_unit="lb")
    res_kg = execute_nlq_spec(spec, db_path=db_path, primary_unit="kg")
    assert "lb" in res_lb.answer
    assert "kg" in res_kg.answer