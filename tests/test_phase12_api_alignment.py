"""Headless unit and FastAPI TestClient suite for Stage 2 Phase 12 (API Contract Alignment)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.export_openapi import DEFAULT_OPENAPI_PATH
from src.api.app import create_app
from src.api.session_store import VisitorSessionStore
from src.database.db import (
    count_catches,
    end_session,
    get_all_swim_stints,
    get_catch_by_id,
    get_session_stints,
    init_db,
    log_catch,
    normalize_season_name,
    query_catches,
    start_session,
    switch_swim,
    uk_meteorological_season,
)
from src.utils.auth import AuthConfig, hash_passphrase

REPO_ROOT = Path(__file__).resolve().parents[1]


def _build_api(
    tmp_path: Path,
    *,
    public_demo_enabled: bool = False,
    pin_hash: str | None = None,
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
        demo_session_count=1,
        demo_rng_seed=12,
        frontend_dist_dir=None,
    )
    return api, live_db, test_db, demo_dir


def _seed_phase12_fixture(db_path: Path) -> dict[str, int]:
    """Seed deterministic multi-lake, multi-season, multi-stint, and comma-tackle records."""
    init_db(db_path, force=True)

    # 1. Dovecote — Spring closed 20h session (2 stints: Motorway 12h + Snags 8h), 2 catches
    s_dove_spring = start_session(
        "Dovecote",
        "Motorway Swim",
        start_time="2026-04-10T18:00:00Z",
        db_path=db_path,
    )
    st_dove_m = get_session_stints(s_dove_spring, db_path=db_path)[0]["id"]
    c1 = log_catch(
        s_dove_spring,
        "Dovecote",
        "Motorway Swim",
        "Mirror",
        "Left",
        15000,
        caught_at="2026-04-11T04:00:00Z",
        swim_stint_id=st_dove_m,
        db_path=db_path,
        bait="Cell Boilie",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="SW",
    )
    st_dove_snags = switch_swim(
        s_dove_spring,
        "The Snags",
        switched_at="2026-04-11T06:00:00Z",
        db_path=db_path,
    )
    c2 = log_catch(
        s_dove_spring,
        "Dovecote",
        "The Snags",
        "Common",
        "Right",
        11000,
        caught_at="2026-04-11T10:00:00Z",
        swim_stint_id=st_dove_snags,
        db_path=db_path,
        bait="Krill, 15mm",
        rig="Chod Rig",
        pressure_trend="Steady",
        wind_direction="W",
    )
    end_session(s_dove_spring, end_time="2026-04-11T14:00:00Z", db_path=db_path)

    # 2. Dovecote — Spring closed 10h blank session (Motorway Swim 10h, 0 catches)
    s_dove_blank = start_session(
        "Dovecote",
        "Motorway Swim",
        start_time="2026-04-20T06:00:00Z",
        db_path=db_path,
    )
    end_session(s_dove_blank, end_time="2026-04-20T16:00:00Z", db_path=db_path)

    # 3. Pit 2 — Cross-season overnighter starting May 31 18:00Z (Spring) -> June 1 14:00Z (20h)
    # Catch at 2026-05-31T23:30:00Z is 2026-06-01 00:30 BST (UK Summer)!
    # Session starts in Spring so Spring effort gets 20h and 0% blank rate (NOT falsely blank!).
    s_pit_cross = start_session(
        "Pit 2",
        "The Point, Far Bank",
        start_time="2026-05-31T18:00:00Z",
        db_path=db_path,
    )
    st_pit_point = get_session_stints(s_pit_cross, db_path=db_path)[0]["id"]
    c3 = log_catch(
        s_pit_cross,
        "Pit 2",
        "The Point, Far Bank",
        "Mirror",
        "Middle",
        18000,
        caught_at="2026-05-31T23:30:00Z",
        swim_stint_id=st_pit_point,
        db_path=db_path,
        bait="Cell Boilie",
        rig="Slip-D Rig",
        pressure_trend="Rising",
        wind_direction="SW",
    )
    end_session(s_pit_cross, end_time="2026-06-01T14:00:00Z", db_path=db_path)

    # 4. Pit 2 — Autumn closed 12h session with legacy swim_stint_id=None catch
    s_pit_autumn = start_session(
        "Pit 2",
        "Motorway Swim",
        start_time="2026-10-12T06:00:00Z",
        db_path=db_path,
    )
    c4 = log_catch(
        s_pit_autumn,
        "Pit 2",
        "Motorway Swim",
        "Common",
        "Left",
        12000,
        caught_at="2026-10-12T12:00:00Z",
        swim_stint_id=None,
        db_path=db_path,
        bait="Pink Wafter",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="NE",
    )
    end_session(s_pit_autumn, end_time="2026-10-12T18:00:00Z", db_path=db_path)

    # 5. Dovecote — Winter OPEN session (excluded from Option B closed hours & blank rate!)
    s_dove_winter_open = start_session(
        "Dovecote",
        "Motorway Swim",
        start_time="2026-12-15T08:00:00Z",
        db_path=db_path,
    )
    st_dove_open = get_session_stints(s_dove_winter_open, db_path=db_path)[0]["id"]
    c5 = log_catch(
        s_dove_winter_open,
        "Dovecote",
        "Motorway Swim",
        "Mirror",
        "Right",
        21000,
        caught_at="2026-12-15T14:00:00Z",
        swim_stint_id=st_dove_open,
        db_path=db_path,
        bait="Krill, 15mm",
        rig="Blowback Rig",
        pressure_trend="Steady",
        wind_direction="N",
    )

    return {
        "c1": c1,
        "c2": c2,
        "c3": c3,
        "c4": c4,
        "c5": c5,
    }


def test_compare_lake_and_season_effort_safe_boundaries_and_validation(tmp_path: Path) -> None:
    """Verify Lake and Season comparisons, UK BST boundaries, cross-season trips, and 400 validation."""
    assert uk_meteorological_season("2026-05-31T22:59:00Z") == "Spring"
    assert uk_meteorological_season("2026-05-31T23:30:00Z") == "Summer"  # 00:30 BST on 1 Jun
    assert uk_meteorological_season("2026-08-31T23:15:00Z") == "Autumn"  # 00:15 BST on 1 Sep
    assert uk_meteorological_season("2026-12-01T00:00:00Z") == "Winter"
    assert normalize_season_name("  sPrInG ") == "Spring"
    with pytest.raises(ValueError, match="Unsupported season"):
        normalize_season_name("Monsoon")

    api, live_db, _, _ = _build_api(tmp_path)
    _seed_phase12_fixture(live_db)

    with TestClient(api) as client:
        # 1. Lake A vs Lake B ignores outer lake_name filter (lake_scope=None) and computes Option B effort
        lake_res = client.get(
            "/api/analytics/compare",
            params={
                "mode": "lake",
                "value_a": "dovecote",
                "value_b": "Pit 2",
                "lake_name": "Pit 2",  # must be ignored in mode=lake
            },
        )
        assert lake_res.status_code == 200
        lake_body = lake_res.json()
        assert lake_body["mode"] == "lake"
        assert lake_body["lake_scope"] is None

        # Dovecote: 3 total catches (including open Winter PB 21000g), 2 closed sessions (1 blank -> 50%),
        # 30.0h closed hours, 2 catches in closed sessions -> 15.0 h/fish
        side_a = lake_body["side_a"]
        assert side_a["label"] == "Lake A: dovecote"
        assert side_a["total"] == 3
        assert side_a["max_grams"] == 21000
        assert side_a["effort_safe"] is True
        assert side_a["closed_sessions"] == 2
        assert side_a["blank_rate_pct"] == 50.0
        assert side_a["hours_fished"] == 30.0
        assert side_a["hours_per_fish"] == 15.0

        # Pit 2: 2 catches, 2 closed sessions (0 blanks -> 0%), 32.0h closed hours -> 16.0 h/fish
        side_b = lake_body["side_b"]
        assert side_b["label"] == "Lake B: Pit 2"
        assert side_b["total"] == 2
        assert side_b["max_grams"] == 18000
        assert side_b["effort_safe"] is True
        assert side_b["closed_sessions"] == 2
        assert side_b["blank_rate_pct"] == 0.0
        assert side_b["hours_fished"] == 32.0
        assert side_b["hours_per_fish"] == 16.0

        # 2. Season A vs Season B (global): cross-season Pit 2 trip (started May 31) is NOT a Spring blank
        season_res = client.get(
            "/api/analytics/compare",
            params={"mode": "season", "value_a": "spring", "value_b": "SUMMER"},
        )
        assert season_res.status_code == 200
        s_body = season_res.json()
        assert s_body["mode"] == "season"
        assert s_body["lake_scope"] is None

        # Spring: 2 catches landed in Spring (c1, c2); 3 closed sessions starting in Spring (50h total,
        # 1 true blank -> 33.3%, 3 catches across those closed sessions -> 16.67 h/fish)
        sp = s_body["side_a"]
        assert sp["value"] == "Spring"
        assert sp["label"] == "Season A: Spring"
        assert sp["total"] == 2
        assert sp["effort_safe"] is True
        assert sp["closed_sessions"] == 3
        assert sp["blank_rate_pct"] == 33.3
        assert sp["hours_fished"] == 50.0
        assert sp["hours_per_fish"] == 16.67

        # Summer: 1 catch landed in UK Summer (c3 @ May 31 23:30Z = Jun 1 00:30 BST), 0 sessions started in Summer
        su = s_body["side_b"]
        assert su["value"] == "Summer"
        assert su["label"] == "Season B: Summer"
        assert su["total"] == 1
        assert su["max_grams"] == 18000
        assert su["effort_safe"] is True
        assert su["closed_sessions"] == 0
        assert su["blank_rate_pct"] is None
        assert su["hours_fished"] == 0.0
        assert su["hours_per_fish"] is None

        # 3. Lake-scoped Season comparison (Pit 2 only): Spring has 1 closed session (20h, 0% blank), Autumn 1 (12h)
        pit_season = client.get(
            "/api/analytics/compare",
            params={
                "mode": "season",
                "value_a": "Spring",
                "value_b": "Autumn",
                "lake_name": "pit 2",
            },
        )
        assert pit_season.status_code == 200
        ps = pit_season.json()
        assert ps["lake_scope"] == "pit 2"
        assert ps["side_a"]["closed_sessions"] == 1
        assert ps["side_a"]["blank_rate_pct"] == 0.0
        assert ps["side_a"]["hours_fished"] == 20.0
        assert ps["side_a"]["hours_per_fish"] == 20.0
        assert ps["side_b"]["total"] == 1
        assert ps["side_b"]["closed_sessions"] == 1
        assert ps["side_b"]["hours_fished"] == 12.0
        assert ps["side_b"]["hours_per_fish"] == 12.0

        # 4. Winter has only an OPEN session -> closed_sessions=0, hours_fished=0.0, total=1
        win_res = client.get(
            "/api/analytics/compare",
            params={"mode": "season", "value_a": "Winter", "value_b": "Autumn"},
        )
        assert win_res.status_code == 200
        win = win_res.json()["side_a"]
        assert win["total"] == 1
        assert win["max_grams"] == 21000
        assert win["closed_sessions"] == 0
        assert win["blank_rate_pct"] is None
        assert win["hours_fished"] == 0.0
        assert win["hours_per_fish"] is None

        # 5. Unrecognized season -> HTTP 400
        bad_season = client.get(
            "/api/analytics/compare",
            params={"mode": "season", "value_a": "Dry Season", "value_b": "Spring"},
        )
        assert bad_season.status_code == 400
        assert "Unsupported season" in bad_season.json()["detail"]


def test_compare_swim_stint_effort_and_bait_moon_effort_math_trap(tmp_path: Path) -> None:
    """Verify completed-stint Swim effort (blank_rate_pct=None) and strict Bait/Moon Effort Math Trap."""
    api, live_db, _, _ = _build_api(tmp_path)
    ids = _seed_phase12_fixture(live_db)

    # Verify get_all_swim_stints case-insensitive lake filter fix directly
    assert len(get_all_swim_stints(lake_name="dovecote", db_path=live_db)) == 4
    assert len(get_all_swim_stints(lake_name="PIT 2", db_path=live_db)) == 2

    phase_a = str(get_catch_by_id(ids["c1"], db_path=live_db)["moon_phase"])
    phase_b = str(get_catch_by_id(ids["c3"], db_path=live_db)["moon_phase"])

    with TestClient(api) as client:
        # 1. Global Swim comparison: Motorway Swim has closed stints 12h + 10h + 12h = 34h (open Winter stint excluded!)
        # Closed catches on Motorway Swim: c1 (in closed stint) + c4 (swim_stint_id=None in closed session) = 2 -> 17.0 h/fish
        # Total catches on Motorway Swim: 3 (includes open Winter catch c5)
        swim_res = client.get(
            "/api/analytics/compare",
            params={"mode": "swim", "value_a": "motorway swim", "value_b": "The Snags"},
        )
        assert swim_res.status_code == 200
        sw = swim_res.json()
        assert sw["mode"] == "swim"

        sa = sw["side_a"]
        assert sa["total"] == 3
        assert sa["max_grams"] == 21000
        assert sa["effort_safe"] is True
        assert sa["closed_sessions"] is None
        assert sa["blank_rate_pct"] is None  # Effort Math Trap: no whole-session blank rate on swims
        assert sa["hours_fished"] == 34.0
        assert sa["hours_per_fish"] == 17.0

        # The Snags: 1 closed stint (8h), 1 catch -> 8.0 h/fish
        sb = sw["side_b"]
        assert sb["total"] == 1
        assert sb["effort_safe"] is True
        assert sb["closed_sessions"] is None
        assert sb["blank_rate_pct"] is None
        assert sb["hours_fished"] == 8.0
        assert sb["hours_per_fish"] == 8.0

        # 2. Lake-scoped Swim comparison (case-insensitive lake_name="dovecote"): Motorway Swim = 22h, 1 closed catch -> 22.0 h/fish
        dove_swim = client.get(
            "/api/analytics/compare",
            params={
                "mode": "swim",
                "value_a": "Motorway Swim",
                "value_b": "The Snags",
                "lake_name": "dovecote",
            },
        )
        assert dove_swim.status_code == 200
        dsa = dove_swim.json()["side_a"]
        assert dsa["total"] == 2
        assert dsa["hours_fished"] == 22.0
        assert dsa["hours_per_fish"] == 22.0
        assert dsa["blank_rate_pct"] is None
        assert dsa["closed_sessions"] is None

        # 3. Bait comparison (catch-only — strictly Effort Math Trap protected!)
        bait_res = client.get(
            "/api/analytics/compare",
            params={"mode": "bait", "value_a": "cell boilie", "value_b": "Krill, 15mm"},
        )
        assert bait_res.status_code == 200
        bb = bait_res.json()
        assert bb["mode"] == "bait"
        assert bb["side_a"]["label"] == "Bait A: cell boilie"
        assert bb["side_a"]["total"] == 2
        assert bb["side_a"]["max_grams"] == 18000
        assert bb["side_b"]["label"] == "Bait B: Krill, 15mm"
        assert bb["side_b"]["total"] == 2
        assert bb["side_b"]["max_grams"] == 21000
        for side in (bb["side_a"], bb["side_b"]):
            assert side["effort_safe"] is False
            assert side["closed_sessions"] is None
            assert side["blank_rate_pct"] is None
            assert side["hours_fished"] is None
            assert side["hours_per_fish"] is None

        # Lake-scoped Bait comparison narrows Cell Boilie to Dovecote (1 catch, 15000g)
        bait_scoped = client.get(
            "/api/analytics/compare",
            params={
                "mode": "bait",
                "value_a": "Cell Boilie",
                "value_b": "Pink Wafter",
                "lake_name": "Dovecote",
            },
        )
        assert bait_scoped.status_code == 200
        assert bait_scoped.json()["side_a"]["total"] == 1
        assert bait_scoped.json()["side_b"]["total"] == 0
        assert bait_scoped.json()["side_a"]["effort_safe"] is False

        # 4. Moon comparison (catch-only — strictly Effort Math Trap protected!)
        moon_res = client.get(
            "/api/analytics/compare",
            params={"mode": "moon", "value_a": phase_a.lower(), "value_b": phase_b.upper()},
        )
        assert moon_res.status_code == 200
        mb = moon_res.json()
        for side in (mb["side_a"], mb["side_b"]):
            assert side["effort_safe"] is False
            assert side["closed_sessions"] is None
            assert side["blank_rate_pct"] is None
            assert side["hours_fished"] is None
            assert side["hours_per_fish"] is None


def test_multi_value_and_season_catches_api_and_db_filters(tmp_path: Path) -> None:
    """Verify multi-value repeated params, comma safety, blank ignoring, season pagination, and DB merging."""
    api, live_db, _, _ = _build_api(tmp_path)
    ids = _seed_phase12_fixture(live_db)

    phase_c1 = str(get_catch_by_id(ids["c1"], db_path=live_db)["moon_phase"])
    phase_c4 = str(get_catch_by_id(ids["c4"], db_path=live_db)["moon_phase"])

    # 1. Direct DB singular + plural merging & count_catches parity
    merged = query_catches(
        lake_name="dovecote",
        lake_names=["Pit 2", "  "],
        rods=["Left", "Middle"],
        baits=["Cell Boilie", "Pink Wafter"],
        db_path=live_db,
    )
    assert len(merged) == 3
    assert (
        count_catches(
            lake_name="dovecote",
            lake_names=["Pit 2", ""],
            rods=["Left", "Middle"],
            baits=["Cell Boilie", "Pink Wafter"],
            db_path=live_db,
        )
        == 3
    )

    with TestClient(api) as client:
        # 2. Multi-value lakes + baits with comma inside bait name ("Krill, 15mm") preserved verbatim
        multi_bait = client.get(
            "/api/catches",
            params=[
                ("lake_name", "Dovecote"),
                ("lake_name", "Pit 2"),
                ("bait", "Krill, 15mm"),
                ("bait", "Pink Wafter"),
                ("sort_by", "weight_desc"),
            ],
        )
        assert multi_bait.status_code == 200
        mb_body = multi_bait.json()
        assert mb_body["total"] == 3
        assert [c["weight_grams"] for c in mb_body["items"]] == [21000, 12000, 11000]

        # 3. Comma inside swim name ("The Point, Far Bank") + blank query value ignored
        comma_swim = client.get(
            "/api/catches",
            params=[
                ("swim_name", ""),
                ("swim_name", "The Point, Far Bank"),
                ("swim_name", "The Snags"),
            ],
        )
        assert comma_swim.status_code == 200
        assert comma_swim.json()["total"] == 2

        # 4. Multi-value species, rods, rigs, pressure trends, wind directions, and case-insensitive moon phases
        compound = client.get(
            "/api/catches",
            params=[
                ("carp_type", "Mirror"),
                ("carp_type", "Common"),
                ("rod", "Left"),
                ("rod", "Right"),
                ("rig", "Ronnie Rig"),
                ("rig", "Blowback Rig"),
                ("pressure_trend", "falling"),
                ("pressure_trend", "steady"),
                ("wind_direction", "sw"),
                ("wind_direction", "ne"),
                ("wind_direction", "n"),
                ("moon_phase", phase_c1.lower()),
                ("moon_phase", phase_c4.upper()),
            ],
        )
        assert compound.status_code == 200
        assert compound.json()["total"] == 2
        assert {c["id"] for c in compound.json()["items"]} == {ids["c1"], ids["c4"]}

        # 5. Multi-value UK seasons + pagination parity (Spring has c1, c2; Summer has c3 @ May 31 23:30Z BST)
        season_p1 = client.get(
            "/api/catches",
            params=[
                ("season", "spring"),
                ("season", "Summer"),
                ("sort_by", "weight_desc"),
                ("limit", "2"),
                ("offset", "0"),
            ],
        )
        assert season_p1.status_code == 200
        sp1 = season_p1.json()
        assert sp1["total"] == 3
        assert sp1["has_more"] is True
        assert [c["weight_grams"] for c in sp1["items"]] == [18000, 15000]

        season_p2 = client.get(
            "/api/catches",
            params=[
                ("season", "Spring"),
                ("season", "Summer"),
                ("sort_by", "weight_desc"),
                ("limit", "2"),
                ("offset", "2"),
            ],
        )
        assert season_p2.status_code == 200
        sp2 = season_p2.json()
        assert sp2["total"] == 3
        assert sp2["has_more"] is False
        assert [c["weight_grams"] for c in sp2["items"]] == [11000]

        # 6. Blank-only query params act as unfiltered (all 5 catches)
        blank_only = client.get("/api/catches", params=[("lake_name", "   "), ("season", "")])
        assert blank_only.status_code == 200
        assert blank_only.json()["total"] == 5

        # 7. Validation errors: invalid season -> 400; invalid carp_type/rod -> 422
        bad_season = client.get("/api/catches", params=[("season", "Dry")])
        assert bad_season.status_code == 400
        assert "Unsupported season" in bad_season.json()["detail"]

        assert client.get("/api/catches", params=[("carp_type", "Pike")]).status_code == 422
        assert client.get("/api/catches", params=[("rod", "Spare")]).status_code == 422


def test_phase12_demo_live_isolation_pure_layer_and_openapi_contract(tmp_path: Path) -> None:
    """Verify Demo/Live DB isolation on Phase 12 routes, pure-layer AST guard, and OpenAPI schema."""
    pin_hash = hash_passphrase("phase12-isolation", iterations=1000)
    api, live_db, _, _ = _build_api(tmp_path, public_demo_enabled=True, pin_hash=pin_hash)

    init_db(live_db, force=True)
    s_live = start_session(
        "Private Syndicate",
        "Hidden Corner",
        start_time="2026-04-01T10:00:00Z",
        db_path=live_db,
    )
    log_catch(
        s_live,
        "Private Syndicate",
        "Hidden Corner",
        "Mirror",
        "Left",
        24500,
        caught_at="2026-04-01T15:00:00Z",
        db_path=live_db,
        bait="Secret Boilie",
    )
    end_session(s_live, end_time="2026-04-01T20:00:00Z", db_path=live_db)

    with TestClient(api) as visitor, TestClient(api) as owner:
        # Demo visitor cannot see Private Syndicate in compare or multi-value catches
        demo_cmp = visitor.get(
            "/api/analytics/compare",
            params={"mode": "lake", "value_a": "Private Syndicate", "value_b": "Other"},
        )
        assert demo_cmp.status_code == 200
        assert demo_cmp.json()["side_a"]["total"] == 0
        assert demo_cmp.json()["side_a"]["closed_sessions"] == 0

        demo_catches = visitor.get(
            "/api/catches",
            params=[("lake_name", "Private Syndicate"), ("bait", "Secret Boilie")],
        )
        assert demo_catches.status_code == 200
        assert demo_catches.json()["total"] == 0

        # Owner unlocks into Live -> sees Private Syndicate with effort stats
        assert owner.post("/api/auth/unlock", json={"passphrase": "phase12-isolation"}).status_code == 200
        live_cmp = owner.get(
            "/api/analytics/compare",
            params={"mode": "lake", "value_a": "Private Syndicate", "value_b": "Other"},
        )
        assert live_cmp.status_code == 200
        assert live_cmp.json()["side_a"]["total"] == 1
        assert live_cmp.json()["side_a"]["closed_sessions"] == 1
        assert live_cmp.json()["side_a"]["hours_fished"] == 10.0

    # Pure-layer AST check: db.py and analytics_service.py stay free of UI, HTTP, and AI imports
    for rel_path in ("src/database/db.py", "src/services/analytics_service.py"):
        tree = ast.parse((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        forbidden = [
            mod
            for mod in imported
            if mod in {"streamlit", "plotly", "src.ui", "urllib", "httpx", "requests"}
            or mod.startswith(("streamlit.", "plotly.", "src.ui.", "urllib."))
        ]
        assert forbidden == [], f"{rel_path} imported forbidden module(s): {forbidden}"

    # Verify checked-in docs/openapi.json exposes the full Phase 12 contract
    spec = json.loads(DEFAULT_OPENAPI_PATH.read_text(encoding="utf-8"))
    compare_params = {
        p["name"]: p for p in spec["paths"]["/api/analytics/compare"]["get"]["parameters"]
    }
    assert set(compare_params["mode"]["schema"]["enum"]) == {
        "lake",
        "swim",
        "bait",
        "season",
        "moon",
    }

    side_props = spec["components"]["schemas"]["ComparisonSideDTO"]["properties"]
    for effort_field in (
        "effort_safe",
        "closed_sessions",
        "blank_rate_pct",
        "hours_fished",
        "hours_per_fish",
    ):
        assert effort_field in side_props

    catches_params = {p["name"]: p for p in spec["paths"]["/api/catches"]["get"]["parameters"]}
    for multi_param in (
        "lake_name",
        "swim_name",
        "carp_type",
        "rod",
        "moon_phase",
        "bait",
        "rig",
        "pressure_trend",
        "wind_direction",
        "season",
    ):
        assert multi_param in catches_params
        any_of = catches_params[multi_param]["schema"].get("anyOf", [])
        assert any(branch.get("type") == "array" for branch in any_of), (
            f"Expected {multi_param} to accept an array in OpenAPI schema"
        )
