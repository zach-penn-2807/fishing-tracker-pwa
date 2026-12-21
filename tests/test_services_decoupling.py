"""Headless unit and architectural boundary tests for Frontend Migration Phase 5."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import app
from src.database.db import (
    get_catch_by_id,
    init_db,
    log_catch,
    start_session,
)
from src.database.demo_sandbox import DEMO_DB_PATH_STATE_KEY, provision_demo_sandbox
from src.services import (
    analytics_service,
    app_service,
    lake_service,
    transfer_service,
)
from src.services.analytics_service import (
    DEMO_NLQ_USED_COUNT_KEY,
    ComparisonSummary,
    build_comparison_summary,
    resolve_active_nlq_result,
    submit_nlq_preset,
    submit_nlq_question,
)
from src.services.app_service import (
    OWNER_UNLOCKED_STATE_KEY,
    TEST_MODE_STATE_KEY,
    clear_environment_transient_state,
    handle_owner_lock,
    handle_owner_unlock_submit,
)
from src.ui import (
    analytics_tab,
    conditions_tab,
    dev_tools_page,
    offline_bridge,
    transfer_page,
)
from src.ui.auth_cookie import PENDING_COOKIE_ACTION_KEY
from src.utils import nlq, weather
from src.utils.auth import hash_passphrase, verify_owner_token
from src.utils.formatting import PRIMARY_UNIT_STATE_KEY
from src.utils.nlq import GeminiConfig, NLQQuerySpec, clear_nlq_cache
from src.utils.notifications import NotificationConfig
from src.utils.transfer import AnomalyFlag
from src.utils.weather import BackfillReport, clear_weather_cache

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeNotifyResponse:
    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __enter__(self) -> _FakeNotifyResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _iter_imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    return imported


def test_phase5_layer_boundaries_and_shim_parity() -> None:
    """Assert zero streamlit/src.ui imports in src/services/*, zero cross-tab imports, and shim parity."""
    for py_file in sorted((REPO_ROOT / "src" / "services").glob("*.py")):
        modules = _iter_imported_modules(py_file)
        forbidden = [
            mod
            for mod in modules
            if mod == "streamlit"
            or mod.startswith("streamlit.")
            or mod == "src.ui"
            or mod.startswith("src.ui.")
        ]
        assert forbidden == [], f"{py_file.name} has forbidden UI/Streamlit imports: {forbidden}"

    # analytics_service must stay Plotly-free so Phase 9 FastAPI skips Plotly cleanly
    analytics_svc_imports = _iter_imported_modules(
        REPO_ROOT / "src" / "services" / "analytics_service.py"
    )
    assert not any(
        mod == "plotly" or mod.startswith("plotly.") for mod in analytics_svc_imports
    )

    # Eliminated cross-UI imports
    conditions_imports = _iter_imported_modules(REPO_ROOT / "src" / "ui" / "conditions_tab.py")
    assert not any(
        mod == "src.ui.dev_tools_page" or mod.startswith("src.ui.dev_tools_page.")
        for mod in conditions_imports
    )
    dev_tools_imports = _iter_imported_modules(REPO_ROOT / "src" / "ui" / "dev_tools_page.py")
    assert not any(
        mod == "src.ui.analytics_tab" or mod.startswith("src.ui.analytics_tab.")
        for mod in dev_tools_imports
    )

    # Re-export identity parity across thin UI shims
    assert conditions_tab.build_conditions_lake_options is lake_service.build_conditions_lake_options
    assert conditions_tab.load_lake_conditions_report is lake_service.load_lake_conditions_report
    assert dev_tools_page.save_lake_location_manual is lake_service.save_lake_location_manual
    assert dev_tools_page.can_run_weather_backfill is lake_service.can_run_weather_backfill

    assert transfer_page.apply_anomaly_edits is transfer_service.apply_anomaly_edits
    assert transfer_page.can_execute_import is transfer_service.can_execute_import
    assert transfer_page._fetch_export_filter_options is transfer_service.fetch_export_filter_options

    assert analytics_tab.load_analytics_snapshot is analytics_service.load_analytics_snapshot
    assert analytics_tab.submit_nlq_question is analytics_service.submit_nlq_question
    assert analytics_tab.build_comparison_summary is analytics_service.build_comparison_summary

    assert app.AppModeContext is app_service.AppModeContext
    assert app.resolve_app_mode is app_service.resolve_app_mode
    assert dev_tools_page.clear_environment_transient_state is app_service.clear_environment_transient_state
    assert dev_tools_page.format_storage_status is app_service.format_storage_status
    assert offline_bridge.OFFLINE_BRIDGE_TRANSIENT_KEYS is app_service.OFFLINE_BRIDGE_TRANSIENT_KEYS


def test_clear_environment_transient_state_clears_inline_edit_keys_and_flushes_caches() -> None:
    """Verify inline-edit/mismatch key cleanup and clear_caches=True vs False behavior."""
    clear_nlq_cache()
    clear_weather_cache()

    dummy_spec = NLQQuerySpec(is_supported=True, aggregation_intent="summary")
    nlq._TRANSLATION_CACHE[("scope1", "q", "v")] = (1.0, dummy_spec)
    nlq._SCOPE_TRANSLATION_CACHE[("scope1", "q", "2026-12-21")] = (1.0, dummy_spec)
    weather._CATCH_WEATHER_CACHE[(52.04, -0.76, "2026-06-15T12:00")] = (1.0, None)
    weather._CONDITIONS_WINDOW_CACHE[(52.04, -0.76)] = (1.0, {})

    def _build_state() -> dict[str, Any]:
        return {
            # Must be preserved
            TEST_MODE_STATE_KEY: True,
            OWNER_UNLOCKED_STATE_KEY: True,
            PRIMARY_UNIT_STATE_KEY: "kg",
            DEMO_NLQ_USED_COUNT_KEY: 2,
            "unrelated_pref": "keep-me",
            # Existing transient keys
            "pending_catch_mismatch": {"catch_id": 1},
            "transfer_working_payload": {"sessions": []},
            "anom_0_session": "val",
            "flag_match_0_c1": True,
            "nlq_active_payload": {"question": "Best bait?"},
            "offline_sync_last_report": {"synced": 1},
            # Newly cleared inline-edit & mismatch prefixes
            "log_edit_sess_1": True,
            "log_edit_stint_2": True,
            "log_edit_catch_3": True,
            "log_confirm_del_catch_3": True,
            "log_catch_mismatch_3": {"target_stint": 1},
            "editing_session_10": True,
            "editing_stint_11": True,
            "editing_catch_12": True,
            "confirm_del_stint_11": True,
            "catch_stint_mismatch_12": {"target_stint": 10},
        }

    # 1. clear_caches=False (Demo Seed/Clear path): clears keys, keeps global caches warm
    demo_state = _build_state()
    removed_no_flush = clear_environment_transient_state(demo_state, clear_caches=False)
    for prefix_key in (
        "log_edit_sess_1",
        "log_confirm_del_catch_3",
        "log_catch_mismatch_3",
        "editing_session_10",
        "confirm_del_stint_11",
        "catch_stint_mismatch_12",
    ):
        assert prefix_key in removed_no_flush
        assert prefix_key not in demo_state

    assert demo_state == {
        TEST_MODE_STATE_KEY: True,
        OWNER_UNLOCKED_STATE_KEY: True,
        PRIMARY_UNIT_STATE_KEY: "kg",
        DEMO_NLQ_USED_COUNT_KEY: 2,
        "unrelated_pref": "keep-me",
    }
    assert len(nlq._TRANSLATION_CACHE) == 1
    assert len(nlq._SCOPE_TRANSLATION_CACHE) == 1
    assert len(weather._CATCH_WEATHER_CACHE) == 1
    assert len(weather._CONDITIONS_WINDOW_CACHE) == 1

    # 2. Default clear_caches=True (Live/Test/Owner transitions): clears keys AND flushes caches
    live_state = _build_state()
    removed_with_flush = clear_environment_transient_state(live_state)
    assert "editing_catch_12" in removed_with_flush
    assert "log_edit_catch_3" in removed_with_flush
    assert nlq._TRANSLATION_CACHE == {}
    assert nlq._SCOPE_TRANSLATION_CACHE == {}
    assert weather._CATCH_WEATHER_CACHE == {}
    assert weather._CONDITIONS_WINDOW_CACHE == {}


def test_app_service_owner_unlock_and_lock_are_callback_decoupled_and_flush_caches(
    tmp_path: Path,
) -> None:
    """Verify app_service auth transitions use callbacks without touching Streamlit cookie keys."""
    clear_nlq_cache()
    clear_weather_cache()

    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    stored_hash = hash_passphrase("phase5-owner-pass", iterations=1000)
    now = datetime(2026, 12, 21, 18, 0, 0, tzinfo=UTC)

    state: dict[str, Any] = {"editing_catch_99": True}
    demo_db = provision_demo_sandbox(
        state,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=5,
        now=now,
    )
    assert demo_db.exists()

    nlq._SCOPE_TRANSLATION_CACHE[("demo:x", "q", "2026-12-21")] = (
        1.0,
        NLQQuerySpec(is_supported=True, aggregation_intent="summary"),
    )
    weather._CONDITIONS_WINDOW_CACHE[(52.04, -0.76)] = (1.0, {})

    cookie_events: list[tuple[str, str | None]] = []
    notify_titles: list[str] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeNotifyResponse:
        notify_titles.append(req.headers["Title"])
        return _FakeNotifyResponse()

    unlock_res = handle_owner_unlock_submit(
        "phase5-owner-pass",
        stored_hash,
        state,
        demo_dir=demo_dir,
        now=now + timedelta(seconds=5),
        notify_config=NotificationConfig(ntfy_url="https://ntfy.sh/test-topic"),
        notify_opener=fake_opener,
        on_cookie_set=lambda token: cookie_events.append(("set", token)),
    )
    assert unlock_res.success is True
    assert unlock_res.token is not None
    assert verify_owner_token(unlock_res.token, stored_hash, now=now + timedelta(seconds=10))
    assert cookie_events == [("set", unlock_res.token)]
    assert PENDING_COOKIE_ACTION_KEY not in state
    assert DEMO_DB_PATH_STATE_KEY not in state
    assert not demo_db.exists()
    assert "editing_catch_99" not in state
    assert nlq._SCOPE_TRANSLATION_CACHE == {}
    assert weather._CONDITIONS_WINDOW_CACHE == {}
    assert notify_titles == ["Dad Fishing PWA: Owner Login"]

    # Lock clears state & caches and invokes on_cookie_clear without touching Streamlit keys
    state["log_edit_sess_7"] = True
    weather._CATCH_WEATHER_CACHE[(52.0, -0.7, "2026-06-15T12:00")] = (1.0, None)
    handle_owner_lock(
        state,
        on_cookie_clear=lambda: cookie_events.append(("clear", None)),
    )
    assert state[OWNER_UNLOCKED_STATE_KEY] is False
    assert state[TEST_MODE_STATE_KEY] is False
    assert "log_edit_sess_7" not in state
    assert PENDING_COOKIE_ACTION_KEY not in state
    assert weather._CATCH_WEATHER_CACHE == {}
    assert cookie_events[-1] == ("clear", None)


def test_build_comparison_summary_swim_moon_lake_scope_and_validation(tmp_path: Path) -> None:
    """Verify Compare A vs B dataclasses across swim/moon modes, lake scoping, and validation."""
    db_path = tmp_path / "compare.db"
    init_db(db_path, force=True)

    s_pit = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    c1 = log_catch(
        s_pit, "Pit 2", "The Point", "Mirror", "Left", 14000,
        caught_at="2026-05-11T04:00:00Z", db_path=db_path,
    )
    c2 = log_catch(
        s_pit, "Pit 2", "The Point", "Common", "Right", 10000,
        caught_at="2026-05-11T04:30:00Z", db_path=db_path,
    )
    c3 = log_catch(
        s_pit, "Pit 2", "Willows", "Mirror", "Middle", 18000,
        caught_at="2026-05-25T10:00:00Z", db_path=db_path,
    )

    s_north = start_session("North Lake", "The Point", start_time="2026-06-01T08:00:00Z", db_path=db_path)
    log_catch(
        s_north, "North Lake", "The Point", "Mirror", "Left", 20000,
        caught_at="2026-06-01T12:00:00Z", db_path=db_path,
    )

    # 1. Global swim comparison includes both lakes for "The Point"
    swim_global = build_comparison_summary("swim", "The Point", "Willows", db_path=db_path)
    assert isinstance(swim_global, ComparisonSummary)
    assert swim_global.mode == "swim"
    assert swim_global.lake_scope is None
    assert swim_global.side_a.label == "Swim A: The Point"
    assert swim_global.side_a.total == 3
    assert swim_global.side_a.mirrors == 2
    assert swim_global.side_a.commons == 1
    assert swim_global.side_a.max_grams == 20000
    assert swim_global.side_a.rods["Left"]["total"] == 2
    assert swim_global.side_b.label == "Swim B: Willows"
    assert swim_global.side_b.total == 1
    assert swim_global.side_b.max_grams == 18000

    # 2. Lake-scoped swim comparison isolates Pit 2
    swim_pit = build_comparison_summary(
        "swim", "The Point", "Willows", db_path=db_path, lake_name="Pit 2"
    )
    assert swim_pit.lake_scope == "Pit 2"
    assert swim_pit.side_a.total == 2
    assert swim_pit.side_a.max_grams == 14000
    assert swim_pit.side_a.avg_grams == 12000

    # 3. Moon phase comparison matches exact stored phases
    phase_a = str(get_catch_by_id(c1, db_path=db_path)["moon_phase"])
    phase_b = str(get_catch_by_id(c3, db_path=db_path)["moon_phase"])
    assert get_catch_by_id(c2, db_path=db_path)["moon_phase"] == phase_a
    moon_cmp = build_comparison_summary("moon", phase_a, phase_b, db_path=db_path, lake_name="Pit 2")
    assert moon_cmp.mode == "moon"
    assert moon_cmp.side_a.label == f"Moon A: {phase_a}"
    assert moon_cmp.side_a.total == 2
    assert moon_cmp.side_b.label == f"Moon B: {phase_b}"
    assert moon_cmp.side_b.total == 1

    # 4. Identical value_a == value_b is allowed (safe for dropdown switching)
    same_cmp = build_comparison_summary("swim", "Willows", "Willows", db_path=db_path)
    assert same_cmp.side_a.total == same_cmp.side_b.total == 1

    # 5. Validation errors
    with pytest.raises(ValueError, match="Unsupported comparison mode"):
        build_comparison_summary("rod", "Left", "Right", db_path=db_path)
    with pytest.raises(ValueError, match="non-empty"):
        build_comparison_summary("swim", "   ", "Willows", db_path=db_path)
    with pytest.raises(ValueError, match="non-empty"):
        build_comparison_summary("moon", "Full Moon", "", db_path=db_path)


def test_analytics_service_nlq_helpers_support_include_figure_false(tmp_path: Path) -> None:
    """Verify submit_nlq_preset/question and resolve_active_nlq_result skip Plotly when include_figure=False."""
    clear_nlq_cache()
    db_path = tmp_path / "nlq_no_fig.db"
    init_db(db_path, force=True)
    sid = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    log_catch(
        sid, "Pit 2", "The Point", "Mirror", "Left", 13608,
        caught_at="2026-05-11T04:15:00Z", db_path=db_path,
        bait="Cell 15mm", rig="Ronnie Rig",
    )

    state: dict[str, Any] = {}
    preset_res = submit_nlq_preset(
        state,
        "best_moon_phases",
        db_path=db_path,
        primary_unit="lb",
        include_figure=False,
    )
    assert preset_res.figure is None
    assert preset_res.chart_kind == "moon_phase"
    assert preset_res.chart_data is not None
    assert preset_res.headline_stats is not None

    refreshed = resolve_active_nlq_result(
        state,
        db_path=db_path,
        primary_unit="kg",
        include_figure=False,
    )
    assert refreshed is not None
    assert refreshed.figure is None
    assert refreshed.total_matched == 1

    cfg = GeminiConfig(api_key="fake-key")

    def fake_caller(*_args: object) -> dict[str, Any]:
        return {
            "is_supported": True,
            "aggregation_intent": "summary",
            "recommended_chart": "weight_distribution",
        }

    ai_res = submit_nlq_question(
        state,
        "How did I do?",
        db_path=db_path,
        is_demo_mode=True,
        config=cfg,
        include_figure=False,
        llm_caller=fake_caller,
    )
    assert ai_res.figure is None
    assert ai_res.error is None
    assert ai_res.headline_stats is not None
    assert state[DEMO_NLQ_USED_COUNT_KEY] == 1


def test_lake_service_and_transfer_service_direct_headless_contracts(tmp_path: Path) -> None:
    """Verify lake_service and transfer_service work end-to-end with zero UI imports."""
    clear_weather_cache()
    db_path = tmp_path / "lake_transfer.db"
    init_db(db_path, force=True)

    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T08:00:00Z", db_path=db_path)
    assert sid > 0

    saved = lake_service.save_lake_location_manual("Pit 2", 52.0449, -0.7611, db_path=db_path)
    assert saved == {"lake": "Pit 2", "latitude": 52.04, "longitude": -0.76}
    assert lake_service.build_conditions_lake_options(db_path=db_path) == ["Pit 2"]
    assert lake_service.can_run_weather_backfill(is_demo_mode=True) is False
    assert "already have weather" in lake_service.format_backfill_summary(BackfillReport())

    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("offline")

    loc, report = lake_service.load_lake_conditions_report(
        "Pit 2",
        day_offset=0,
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=offline_opener,
    )
    assert loc is not None and report is not None
    assert report.weather_available is False

    lakes, sessions = transfer_service.fetch_export_filter_options(db_path=db_path)
    assert lakes == ["All", "Pit 2"]
    assert len(sessions) == 1
    assert sessions[0][0] == sid

    payload: dict[str, Any] = {
        "sessions": [
            {
                "temp_session_id": "sess_001",
                "lake_name": "Pit 2",
                "start_time": "2026-06-15T08:00",
                "end_time": None,
                "swim_stints": [
                    {
                        "temp_stint_id": "stint_01",
                        "swim_name": "Unknown Swim",
                        "started_at": "2026-06-15T08:00",
                        "ended_at": None,
                    }
                ],
                "catches": [],
            }
        ]
    }
    flag = AnomalyFlag(
        level="warning",
        entity_type="stint",
        ref_id="stint_01",
        field_name="swim_name",
        message="Unknown Swim",
    )
    assert transfer_service.get_current_value_for_anomaly(payload, flag) == "Unknown Swim"
    edited = transfer_service.apply_anomaly_edits(
        payload,
        {("stint", "stint_01", "swim_name"): "The Point"},
    )
    assert transfer_service.get_current_value_for_anomaly(edited, flag) == "The Point"
    assert transfer_service.resolve_deflagged_refs({"c1": False, "c2": True}) == {"c1"}
