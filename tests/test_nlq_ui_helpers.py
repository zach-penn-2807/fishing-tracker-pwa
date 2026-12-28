"""Headless unit tests for NLQ state helpers in src/services/analytics_service.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.database.db import init_db, log_catch, start_session
from src.services.analytics_service import (
    DEMO_NLQ_MAX_QUESTIONS,
    clear_nlq_state,
    get_demo_nlq_remaining,
    resolve_active_nlq_result,
    submit_nlq_preset,
    submit_nlq_question,
)
from src.utils.nlq import GeminiConfig, clear_nlq_cache


def _seed_ui_db(db_path: Path) -> int:
    init_db(db_path, force=True)
    sid = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    log_catch(
        sid,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        10000,
        caught_at="2026-05-11T04:15:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
    )
    return sid


def test_demo_mode_enforces_three_question_limit_and_keeps_presets_unlimited(tmp_path: Path) -> None:
    clear_nlq_cache()
    db_path = tmp_path / "demo_ui.db"
    _seed_ui_db(db_path)
    state: dict[str, Any] = {}
    cfg = GeminiConfig(api_key="fake-key")

    def fake_caller(*_args: object) -> dict[str, Any]:
        return {"is_supported": True, "aggregation_intent": "summary", "recommended_chart": "weight_distribution"}

    assert get_demo_nlq_remaining(state, is_demo_mode=True) == DEMO_NLQ_MAX_QUESTIONS
    assert get_demo_nlq_remaining(state, is_demo_mode=False) is None

    # Ask 3 distinct questions -> consumes all 3 Demo slots
    for idx in range(DEMO_NLQ_MAX_QUESTIONS):
        res = submit_nlq_question(
            state,
            f"Question number {idx}",
            db_path=db_path,
            is_demo_mode=True,
            config=cfg,
            llm_caller=fake_caller,
        )
        assert res.error is None

    assert get_demo_nlq_remaining(state, is_demo_mode=True) == 0

    # 4th live question is blocked locally with zero API call
    blocked = submit_nlq_question(
        state,
        "Fourth question",
        db_path=db_path,
        is_demo_mode=True,
        config=cfg,
        llm_caller=fake_caller,
    )
    assert blocked.error_code == "demo_limit_reached"

    # Preset chips still work cleanly with 0 API calls
    preset_res = submit_nlq_preset(state, "best_moon_phases", db_path=db_path)
    assert preset_res.error is None
    assert preset_res.source == "preset"
    assert preset_res.total_matched == 1


def test_cached_repeat_question_does_not_spend_extra_demo_quota(tmp_path: Path) -> None:
    clear_nlq_cache()
    db_path = tmp_path / "demo_cache.db"
    _seed_ui_db(db_path)
    state: dict[str, Any] = {}
    cfg = GeminiConfig(api_key="fake-key")

    def fake_caller(*_args: object) -> dict[str, Any]:
        return {"is_supported": True, "aggregation_intent": "summary", "recommended_chart": "weight_distribution"}

    first = submit_nlq_question(
        state,
        "Show my summary",
        db_path=db_path,
        is_demo_mode=True,
        config=cfg,
        today_uk="2026-12-17",
        llm_caller=fake_caller,
    )
    assert not first.from_cache
    assert get_demo_nlq_remaining(state, is_demo_mode=True) == DEMO_NLQ_MAX_QUESTIONS - 1

    second = submit_nlq_question(
        state,
        "  show my SUMMARY ",
        db_path=db_path,
        is_demo_mode=True,
        config=cfg,
        today_uk="2026-12-17",
        llm_caller=fake_caller,
    )
    assert second.from_cache
    assert get_demo_nlq_remaining(state, is_demo_mode=True) == DEMO_NLQ_MAX_QUESTIONS - 1


def test_resolve_active_nlq_result_stays_live_across_new_catches_and_unit_switches(tmp_path: Path) -> None:
    db_path = tmp_path / "live_refresh.db"
    sid = _seed_ui_db(db_path)
    state: dict[str, Any] = {}

    submit_nlq_preset(state, "biggest_5_mirrors", db_path=db_path, primary_unit="lb")

    # Log a brand-new heavier mirror after tapping the preset
    log_catch(
        sid,
        "Pit 2",
        "The Point",
        "Mirror",
        "Right",
        15000,
        caught_at="2026-05-11T08:00:00Z",
        db_path=db_path,
    )

    refreshed_kg = resolve_active_nlq_result(state, db_path=db_path, primary_unit="kg")
    assert refreshed_kg is not None
    assert refreshed_kg.total_matched == 2
    assert refreshed_kg.matched_catches[0]["weight_grams"] == 15000
    assert "15.00 kg" in refreshed_kg.answer

    clear_nlq_state(state)
    assert resolve_active_nlq_result(state, db_path=db_path, primary_unit="kg") is None