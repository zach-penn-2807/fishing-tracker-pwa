"""Headless FastAPI TestClient suite for Phase 9 (Analytics Snapshot, Compare A vs B & Gemini NLQ)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.api.app import app as default_app
from src.api.app import create_app
from src.api.session_store import (
    DEMO_SESSION_COOKIE_NAME,
    ENV_MODE_COOKIE_NAME,
    VisitorSessionStore,
)
from src.database.db import end_session, get_catch_by_id, init_db, log_catch, start_session
from src.services.analytics_service import DEMO_NLQ_MAX_QUESTIONS
from src.utils import nlq_engine
from src.utils.auth import AuthConfig, hash_passphrase
from src.utils.nlq import GeminiConfig, clear_nlq_cache

REPO_ROOT = Path(__file__).resolve().parents[1]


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


def _build_api(
    tmp_path: Path,
    *,
    public_demo_enabled: bool = False,
    pin_hash: str | None = None,
    nlq_config: GeminiConfig | None = None,
    nlq_llm_caller: Any = None,
    now_box: list[datetime] | None = None,
):
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"

    api = create_app(
        live_db_path=live_db,
        test_db_path=test_db,
        demo_dir=demo_dir,
        session_store=VisitorSessionStore(),
        auth_config_loader=lambda: AuthConfig(
            public_demo_enabled=public_demo_enabled,
            pin_hash=pin_hash,
        ),
        nlq_config_loader=lambda: nlq_config,
        nlq_llm_caller=nlq_llm_caller,
        now_provider=(lambda: now_box[0]) if now_box is not None else None,
        demo_session_count=1,
        demo_rng_seed=9,
    )
    return api, live_db, test_db, demo_dir


def _seed_analytics_db(db_path: Path) -> dict[str, int]:
    """Seed deterministic closed, blank, and open sessions across two lakes."""
    init_db(db_path, force=True)

    # 1. Closed 20h session at Pit 2 with 2 catches
    s1 = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    c1 = log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        10000,
        caught_at="2026-05-11T04:15:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="SW",
    )
    c2 = log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Common",
        "Right",
        14000,
        caught_at="2026-05-11T04:30:00Z",
        db_path=db_path,
        bait="Krill Wafter",
        rig="Chod Rig",
        pressure_trend="Steady",
        wind_direction="W",
    )
    end_session(s1, end_time="2026-05-11T14:00:00Z", db_path=db_path)

    # 2. Closed 10h blank session at Pit 2
    s2 = start_session("Pit 2", "Becks", start_time="2026-05-15T06:00:00Z", db_path=db_path)
    end_session(s2, end_time="2026-05-15T16:00:00Z", db_path=db_path)

    # 3. Closed 10h session at North Lake with 1 catch (different moon date)
    s3 = start_session("North Lake", "The Point", start_time="2026-05-25T08:00:00Z", db_path=db_path)
    c3 = log_catch(
        s3,
        "North Lake",
        "The Point",
        "Mirror",
        "Middle",
        16000,
        caught_at="2026-05-25T12:00:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        pressure_trend="Rising",
        wind_direction="SW",
    )
    end_session(s3, end_time="2026-05-25T18:00:00Z", db_path=db_path)

    # 4. Open active session at Pit 2 with a 20kg PB catch (excluded from closed effort math!)
    s4 = start_session("Pit 2", "Willows", start_time="2026-06-01T18:00:00Z", db_path=db_path)
    c4 = log_catch(
        s4,
        "Pit 2",
        "Willows",
        "Mirror",
        "Left",
        20000,
        caught_at="2026-06-02T05:00:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="SW",
    )
    return {"s1": s1, "s2": s2, "s3": s3, "s4": s4, "c1": c1, "c2": c2, "c3": c3, "c4": c4}


def test_analytics_snapshot_effort_exclusion_lake_scoping_and_empty_db(tmp_path: Path) -> None:
    """Verify empty DB snapshot, Option B open-session exclusion, canonical grams, and lake scoping."""
    api, live_db, _, _ = _build_api(tmp_path)

    with TestClient(api) as client:
        # 1. Empty DB returns valid zeroed AnalyticsSnapshotDTO
        empty_res = client.get("/api/analytics/snapshot")
        assert empty_res.status_code == 200
        empty = empty_res.json()
        assert empty["lake_scope"] is None
        assert empty["summary"]["total_catches"] == 0
        assert empty["summary"]["closed_sessions"] == 0
        assert empty["summary"]["hours_per_fish"] is None
        assert empty["summary"]["blank_rate_pct"] is None
        assert len(empty["hourly_bites_uk"]) == 24

        # 2. Seed sessions (3 closed including 1 blank, + 1 open with PB)
        _seed_analytics_db(live_db)

        all_res = client.get("/api/analytics/snapshot")
        assert all_res.status_code == 200
        all_data = all_res.json()
        summary = all_data["summary"]
        assert all_data["lake_scope"] is None
        assert summary["total_catches"] == 4
        assert summary["mirror_count"] == 3
        assert summary["common_count"] == 1
        assert summary["personal_best_grams"] == 20000  # includes open session catch
        assert summary["average_weight_grams"] == 15000
        assert summary["total_sessions"] == 4
        assert summary["closed_sessions"] == 3
        assert summary["open_sessions_excluded"] == 1
        assert summary["blank_sessions"] == 1
        assert summary["blank_rate_pct"] == 33.3
        assert summary["total_hours_fished"] == 40.0
        assert summary["closed_session_catches"] == 3
        assert summary["hours_per_fish"] == 13.33
        assert [pt["weight_grams"] for pt in all_data["pb_progression"]] == [
            10000,
            14000,
            16000,
            20000,
        ]
        assert all_data["bait_rig_matrix"][0]["bait"] == "Mainline Cell 15mm"
        assert all_data["bait_rig_matrix"][0]["catches"] == 3

        # 3. "All Lakes" and whitespace normalize to None
        assert client.get("/api/analytics/snapshot", params={"lake_name": "All Lakes"}).json() == all_data
        assert client.get("/api/analytics/snapshot", params={"lake_name": "   "}).json() == all_data

        # 4. Case-insensitive lake scoping ("pit 2"): 2 closed sessions (1 blank -> 50%), 30h, 2 closed catches -> 15.0 h/fish
        pit_res = client.get("/api/analytics/snapshot", params={"lake_name": "pit 2"})
        assert pit_res.status_code == 200
        pit = pit_res.json()
        assert pit["lake_scope"] == "pit 2"
        p_sum = pit["summary"]
        assert p_sum["total_catches"] == 3
        assert p_sum["personal_best_grams"] == 20000
        assert p_sum["closed_sessions"] == 2
        assert p_sum["open_sessions_excluded"] == 1
        assert p_sum["blank_sessions"] == 1
        assert p_sum["blank_rate_pct"] == 50.0
        assert p_sum["total_hours_fished"] == 30.0
        assert p_sum["hours_per_fish"] == 15.0


def test_analytics_compare_swims_moons_lake_scope_and_validation(tmp_path: Path) -> None:
    """Verify Compare A vs B across swims, lake scoping, case-insensitive moons, and 400/422 errors."""
    api, live_db, _, _ = _build_api(tmp_path)
    ids = _seed_analytics_db(live_db)

    phase_a = str(get_catch_by_id(ids["c1"], db_path=live_db)["moon_phase"])
    phase_b = str(get_catch_by_id(ids["c3"], db_path=live_db)["moon_phase"])
    assert phase_a != phase_b

    with TestClient(api) as client:
        # 1. Global swim comparison includes "The Point" across both lakes (3 catches, PB 16000)
        global_swim = client.get(
            "/api/analytics/compare",
            params={"mode": "swim", "value_a": "The Point", "value_b": "Willows"},
        )
        assert global_swim.status_code == 200
        g_body = global_swim.json()
        assert g_body["mode"] == "swim"
        assert g_body["lake_scope"] is None
        assert g_body["side_a"]["label"] == "Swim A: The Point"
        assert g_body["side_a"]["total"] == 3
        assert g_body["side_a"]["max_grams"] == 16000
        assert g_body["side_a"]["rods"]["Left"]["total"] == 1
        assert g_body["side_b"]["label"] == "Swim B: Willows"
        assert g_body["side_b"]["total"] == 1
        assert g_body["side_b"]["max_grams"] == 20000

        # 2. Lake-scoped swim comparison isolates Pit 2 ("The Point" has 2 catches, PB 14000)
        pit_swim = client.get(
            "/api/analytics/compare",
            params={
                "mode": "swim",
                "value_a": "The Point",
                "value_b": "Willows",
                "lake_name": "Pit 2",
            },
        )
        assert pit_swim.status_code == 200
        p_body = pit_swim.json()
        assert p_body["lake_scope"] == "Pit 2"
        assert p_body["side_a"]["total"] == 2
        assert p_body["side_a"]["max_grams"] == 14000
        assert p_body["side_a"]["avg_grams"] == 12000

        # 3. Moon comparison normalizes case-insensitively to canonical MOON_PHASES
        moon_res = client.get(
            "/api/analytics/compare",
            params={
                "mode": "moon",
                "value_a": phase_a.lower(),
                "value_b": phase_b.upper(),
            },
        )
        assert moon_res.status_code == 200
        m_body = moon_res.json()
        assert m_body["mode"] == "moon"
        assert m_body["side_a"]["value"] == phase_a
        assert m_body["side_a"]["label"] == f"Moon A: {phase_a}"
        assert m_body["side_a"]["total"] == 2
        assert m_body["side_b"]["value"] == phase_b
        assert m_body["side_b"]["total"] == 1

        # 4. Identical value_a == value_b stays allowed
        same = client.get(
            "/api/analytics/compare",
            params={"mode": "swim", "value_a": "Willows", "value_b": "Willows"},
        )
        assert same.status_code == 200
        assert same.json()["side_a"]["total"] == same.json()["side_b"]["total"] == 1

        # 5. Unrecognized moon phase -> 400; blank values -> 400; invalid mode -> 422
        bad_moon = client.get(
            "/api/analytics/compare",
            params={"mode": "moon", "value_a": "Supermoon", "value_b": phase_a},
        )
        assert bad_moon.status_code == 400
        assert "Unsupported moon phase" in bad_moon.json()["detail"]

        assert (
            client.get(
                "/api/analytics/compare",
                params={"mode": "swim", "value_a": "   ", "value_b": "Willows"},
            ).status_code
            == 400
        )
        assert (
            client.get(
                "/api/analytics/compare",
                params={"mode": "rod", "value_a": "Left", "value_b": "Right"},
            ).status_code
            == 422
        )


def test_nlq_presets_listing_execution_units_max_catches_and_404(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Verify GET /api/nlq/presets, all 5 POST presets with zero Plotly/LLM, max_catches cap, and 404."""
    clear_nlq_cache()

    def _forbid_plotly(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("Plotly figure builder must never be invoked by FastAPI NLQ routes!")

    monkeypatch.setattr(nlq_engine, "_build_recommended_figure", _forbid_plotly)

    llm_calls = [0]

    def _forbid_llm(*_args: object) -> Any:
        llm_calls[0] += 1
        raise AssertionError("Presets must never invoke Gemini!")

    api, live_db, _, _ = _build_api(
        tmp_path,
        nlq_config=GeminiConfig(api_key="test-key"),
        nlq_llm_caller=_forbid_llm,
    )
    _seed_analytics_db(live_db)

    with TestClient(api) as client:
        # 1. GET /api/nlq/presets lists all 5 presets and null demo_nlq_remaining in Live Mode
        list_res = client.get("/api/nlq/presets")
        assert list_res.status_code == 200
        list_body = list_res.json()
        assert list_body["demo_nlq_remaining"] is None
        assert list_body["demo_nlq_max_questions"] == DEMO_NLQ_MAX_QUESTIONS
        preset_ids = [p["id"] for p in list_body["presets"]]
        assert preset_ids == [
            "best_moon_phases",
            "top_swims",
            "biggest_5_mirrors",
            "best_bite_hours",
            "winning_bait_rig",
        ]

        # 2. Execute all 5 presets with empty body (defaults to primary_unit="lb", max_catches=50)
        for pid in preset_ids:
            res = client.post(f"/api/nlq/presets/{pid}")
            assert res.status_code == 200
            body = res.json()
            assert body["source"] == "preset"
            assert body["is_supported"] is True
            assert body["error"] is None
            assert body["chart_kind"] is not None
            assert body["chart_data"] is not None
            assert body["headline_stats"] is not None
            assert body["total_matched"] >= 3

        # 3. Unit formatting ("kg") and max_catches capping (1 and 0) preserve full total_matched
        kg_cap = client.post(
            "/api/nlq/presets/biggest_5_mirrors",
            json={"primary_unit": "kg", "max_catches": 1},
        )
        assert kg_cap.status_code == 200
        kg_body = kg_cap.json()
        assert "20.00 kg" in kg_body["answer"]
        assert kg_body["total_matched"] == 3
        assert len(kg_body["matched_catches"]) == 1
        assert kg_body["matched_catches"][0]["weight_grams"] == 20000

        zero_catches = client.post(
            "/api/nlq/presets/best_moon_phases",
            json={"primary_unit": "lb", "max_catches": 0},
        )
        assert zero_catches.status_code == 200
        z_body = zero_catches.json()
        assert z_body["total_matched"] == 4
        assert z_body["matched_catches"] == []
        assert z_body["chart_kind"] == "moon_phase"

        # 4. Invalid max_catches (bool / out of range) -> 422; unknown preset -> 404
        assert (
            client.post("/api/nlq/presets/best_moon_phases", json={"max_catches": True}).status_code
            == 422
        )
        assert (
            client.post("/api/nlq/presets/best_moon_phases", json={"max_catches": 201}).status_code
            == 422
        )
        assert client.post("/api/nlq/presets/nonexistent_preset").status_code == 404

    assert llm_calls[0] == 0


def test_nlq_ask_demo_quota_cached_repeats_and_semantic_error_statuses(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Verify Demo 3-question cap, cache-first repeats at 0 remaining, Live uncapped, and 200/422/429/503."""
    clear_nlq_cache()

    def _forbid_plotly(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("Plotly figure builder must never be invoked by FastAPI NLQ routes!")

    monkeypatch.setattr(nlq_engine, "_build_recommended_figure", _forbid_plotly)

    llm_calls = [0]
    mode_box = ["ok"]
    fixed_now = [datetime(2026, 6, 10, 12, 0, tzinfo=UTC)]

    def _fake_llm(_cfg: Any, _sys: str, _prompt: str, _timeout: float) -> Any:
        llm_calls[0] += 1
        mode = mode_box[0]
        if mode == "off_topic":
            return {
                "is_supported": False,
                "unsupported_reason": "I only answer questions about your carp fishing logbook.",
                "aggregation_intent": "summary",
                "sort_metric": "count",
                "recommended_chart": "none",
            }
        if mode == "rate_limited":
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
        if mode == "timeout":
            raise TimeoutError("request timed out")
        if mode == "invalid_json":
            return "{not valid json"
        return {
            "is_supported": True,
            "aggregation_intent": "summary",
            "sort_metric": "count",
            "recommended_chart": "weight_distribution",
        }

    pin_hash = hash_passphrase("phase9-demo-pass", iterations=1000)
    demo_api, _, _, _ = _build_api(
        tmp_path / "demo_case",
        public_demo_enabled=True,
        pin_hash=pin_hash,
        nlq_config=GeminiConfig(api_key="fake-gemini-key"),
        nlq_llm_caller=_fake_llm,
        now_box=fixed_now,
    )

    with TestClient(demo_api) as visitor:
        # 1. Demo visitor starts with 3 live AI slots
        assert visitor.get("/api/nlq/presets").json()["demo_nlq_remaining"] == 3

        # 2. Ask 3 distinct questions -> demo_remaining drops 2 -> 1 -> 0
        for idx, expected_left in enumerate((2, 1, 0), start=1):
            res = visitor.post(
                "/api/nlq/ask",
                json={"question": f"Show my catch summary #{idx}", "primary_unit": "lb"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["source"] == "ai"
            assert body["is_supported"] is True
            assert body["from_cache"] is False
            assert body["demo_remaining"] == expected_left
            assert body["chart_kind"] == "weight_distribution"

        assert llm_calls[0] == 3

        # 3. At 0 remaining, repeating an already-cached question (even toggled to kg!) returns 200 with 0 LLM calls
        cached_repeat = visitor.post(
            "/api/nlq/ask",
            json={"question": "  show my CATCH SUMMARY #1 ", "primary_unit": "kg", "max_catches": 2},
        )
        assert cached_repeat.status_code == 200
        cr_body = cached_repeat.json()
        assert cr_body["from_cache"] is True
        assert cr_body["demo_remaining"] == 0
        assert "kg" in cr_body["answer"]
        assert len(cr_body["matched_catches"]) <= 2
        assert llm_calls[0] == 3

        # 4. A 4th NEW question returns 429 demo_limit_reached and preserves Demo Set-Cookie
        blocked = visitor.post(
            "/api/nlq/ask",
            json={"question": "Brand new fourth question", "primary_unit": "lb"},
        )
        assert blocked.status_code == 429
        b_body = blocked.json()
        assert b_body["error_code"] == "demo_limit_reached"
        assert b_body["demo_remaining"] == 0
        assert DEMO_SESSION_COOKIE_NAME in blocked.headers.get("set-cookie", "")
        assert llm_calls[0] == 3

        # 5. Instant presets remain 200 OK even when Demo AI quota is 0
        preset_ok = visitor.post("/api/nlq/presets/best_moon_phases")
        assert preset_ok.status_code == 200
        assert preset_ok.json()["demo_remaining"] == 0

    # --- Live Mode: uncapped + all semantic error status codes ---
    clear_nlq_cache()
    llm_calls[0] = 0
    live_api, live_db, _, _ = _build_api(
        tmp_path / "live_case",
        public_demo_enabled=False,
        nlq_config=GeminiConfig(api_key="fake-gemini-key"),
        nlq_llm_caller=_fake_llm,
        now_box=fixed_now,
    )
    _seed_analytics_db(live_db)

    with TestClient(live_api) as owner:
        # 4 distinct questions all succeed in Live Mode (demo_remaining is None)
        for idx in range(4):
            res = owner.post("/api/nlq/ask", json={"question": f"Live query {idx}"})
            assert res.status_code == 200
            assert res.json()["demo_remaining"] is None

        # Blank question -> 422
        assert owner.post("/api/nlq/ask", json={"question": "   "}).status_code == 422

        # Off-topic polite refusal -> 200 OK with is_supported=False, error=None
        mode_box[0] = "off_topic"
        off_topic = owner.post("/api/nlq/ask", json={"question": "What is the capital of France?"})
        assert off_topic.status_code == 200
        ot_body = off_topic.json()
        assert ot_body["is_supported"] is False
        assert ot_body["error"] is None
        assert "fishing logbook" in ot_body["answer"]

        # Upstream Gemini 429 -> 429 rate_limited
        mode_box[0] = "rate_limited"
        rl_res = owner.post("/api/nlq/ask", json={"question": "Rate limited query"})
        assert rl_res.status_code == 429
        assert rl_res.json()["error_code"] == "rate_limited"

        # Upstream Gemini timeout -> 503 timeout
        mode_box[0] = "timeout"
        to_res = owner.post("/api/nlq/ask", json={"question": "Timed out query"})
        assert to_res.status_code == 503
        assert to_res.json()["error_code"] == "timeout"

        # Invalid JSON from translator -> 503 invalid_response
        mode_box[0] = "invalid_json"
        inv_res = owner.post("/api/nlq/ask", json={"question": "Malformed json query"})
        assert inv_res.status_code == 503
        assert inv_res.json()["error_code"] == "invalid_response"

    # Unconfigured Gemini (nlq_config=None) -> 503 not_configured
    unconf_api, _, _, _ = _build_api(
        tmp_path / "unconf_case",
        public_demo_enabled=False,
        nlq_config=None,
    )
    with TestClient(unconf_api) as client:
        unconf_res = client.post("/api/nlq/ask", json={"question": "Biggest mirror?"})
        assert unconf_res.status_code == 503
        assert unconf_res.json()["error_code"] == "not_configured"


def test_nlq_and_analytics_strict_live_demo_isolation_zero_plotly_and_openapi(
    tmp_path: Path,
) -> None:
    """Prove Live/Test/Demo-A/Demo-B DB & NLQ isolation, zero Plotly/UI imports in API, and OpenAPI routes."""
    clear_nlq_cache()
    pin_hash = hash_passphrase("isolation-pass", iterations=1000)

    def _lake_summary_llm(_cfg: Any, _sys: str, _prompt: str, _timeout: float) -> dict[str, Any]:
        return {
            "is_supported": True,
            "aggregation_intent": "summary",
            "sort_metric": "count",
            "recommended_chart": "weight_distribution",
        }

    api, live_db, test_db, _ = _build_api(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
        nlq_config=GeminiConfig(api_key="fake-key"),
        nlq_llm_caller=_lake_summary_llm,
        now_box=[datetime(2026, 6, 15, 12, 0, tzinfo=UTC)],
    )

    # Seed distinct catches in Live DB vs Test DB
    init_db(live_db, force=True)
    s_live = start_session("Secret Live Syndicate", "The Island", start_time="2026-06-01T10:00:00Z", db_path=live_db)
    log_catch(
        s_live, "Secret Live Syndicate", "The Island", "Mirror", "Left", 22222,
        caught_at="2026-06-01T12:00:00Z", db_path=live_db,
    )

    init_db(test_db, force=True)
    s_test = start_session("Test Sandpit", "Peg 1", start_time="2026-06-02T10:00:00Z", db_path=test_db)
    log_catch(
        s_test, "Test Sandpit", "Peg 1", "Common", "Right", 11111,
        caught_at="2026-06-02T12:00:00Z", db_path=test_db,
    )

    with (
        TestClient(api) as visitor_a,
        TestClient(api) as visitor_b,
        TestClient(api) as owner,
    ):
        # Visitor A logs a unique Demo catch and asks an AI question
        s_demo_a = visitor_a.post(
            "/api/sessions",
            json={"lake_name": "Visitor A Pool", "starting_swim": "Alpha Swim", "start_time": "2026-06-10T10:00"},
        ).json()
        visitor_a.post(
            "/api/catches",
            json={
                "session_id": s_demo_a["id"],
                "swim_name": "Alpha Swim",
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 19999,
                "caught_at": "2026-06-10T11:00",
            },
        )

        snap_a = visitor_a.get("/api/analytics/snapshot", params={"lake_name": "Visitor A Pool"}).json()
        snap_b = visitor_b.get("/api/analytics/snapshot", params={"lake_name": "Visitor A Pool"}).json()
        assert snap_a["summary"]["total_catches"] == 1
        assert snap_b["summary"]["total_catches"] == 0

        # Neither Demo visitor can see Live's secret lake or 22222g fish
        assert (
            visitor_a.get("/api/analytics/snapshot", params={"lake_name": "Secret Live Syndicate"}).json()[
                "summary"
            ]["total_catches"]
            == 0
        )

        # NLQ cache is scope-isolated per DB: Visitor A's question does NOT leak cache or data to Visitor B or Live
        ask_a = visitor_a.post("/api/nlq/ask", json={"question": "How am I doing?"}).json()
        ask_b = visitor_b.post("/api/nlq/ask", json={"question": "How am I doing?"}).json()
        assert ask_a["from_cache"] is False
        assert ask_b["from_cache"] is False
        assert 22222 not in [c["weight_grams"] for c in ask_a["matched_catches"]]

        # Unlock Owner into Live Mode -> sees Live 22222g catch, NOT Demo or Test
        assert owner.post("/api/auth/unlock", json={"passphrase": "isolation-pass"}).status_code == 200
        live_snap = owner.get("/api/analytics/snapshot").json()
        assert live_snap["summary"]["total_catches"] == 1
        assert live_snap["summary"]["personal_best_grams"] == 22222

        live_ask = owner.post("/api/nlq/ask", json={"question": "How am I doing?"}).json()
        assert live_ask["from_cache"] is False
        assert live_ask["total_matched"] == 1
        assert live_ask["matched_catches"][0]["weight_grams"] == 22222

        # Switch Owner to Test Mode -> sees Test 11111g catch, NOT Live
        owner.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        test_snap = owner.get("/api/analytics/snapshot").json()
        assert test_snap["summary"]["total_catches"] == 1
        assert test_snap["summary"]["personal_best_grams"] == 11111

    # AST guard: zero plotly, streamlit, or src.ui imports in Phase 9 API modules
    for rel_path in ("src/api/schemas/analytics.py", "src/api/routers/analytics.py"):
        modules = _iter_imported_modules(REPO_ROOT / rel_path)
        forbidden = [
            mod
            for mod in modules
            if mod in {"plotly", "streamlit", "src.ui"}
            or mod.startswith(("plotly.", "streamlit.", "src.ui."))
        ]
        assert forbidden == [], f"{rel_path} has forbidden imports: {forbidden}"

    # Verify full Phase 9 OpenAPI contract on default module-level app
    schema = default_app.openapi()
    paths = schema["paths"]
    assert "get" in paths["/api/analytics/snapshot"]
    assert "get" in paths["/api/analytics/compare"]
    assert "get" in paths["/api/nlq/presets"]
    assert "post" in paths["/api/nlq/presets/{preset_id}"]
    assert "post" in paths["/api/nlq/ask"]
