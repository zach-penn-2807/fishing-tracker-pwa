"""Headless FastAPI tests for Demo-only telemetry hooks, beacon endpoint, and safeguards."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.session_store import VisitorSessionStore
from src.telemetry.config import TelemetryConfig
from src.telemetry.store import NO_TELEMETRY_COOKIE_NAME, TelemetryStore
from src.utils.auth import AuthConfig, hash_passphrase
from src.utils.nlq import GeminiConfig, clear_nlq_cache

_BROWSER_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"
_BASE_NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def _make_demo_app(
    tmp_path: Path,
    telemetry_store: TelemetryStore,
    *,
    public_demo: bool = True,
    require_owner_auth: bool = False,
    nlq_caller: Any | None = None,
    session_store: VisitorSessionStore | None = None,
) -> Any:
    pin_hash = hash_passphrase("owner-secret-pass", iterations=1000)
    return create_app(
        live_db_path=tmp_path / "live.db",
        test_db_path=tmp_path / "test.db",
        demo_dir=tmp_path / "demo_sessions",
        local_media_dir=tmp_path / "media",
        session_store=session_store or VisitorSessionStore(),
        auth_config_loader=lambda: AuthConfig(
            public_demo_enabled=public_demo,
            pin_hash=pin_hash,
            require_owner_auth=require_owner_auth,
        ),
        nlq_config_loader=lambda: GeminiConfig(api_key="fake-demo-key"),
        nlq_llm_caller=nlq_caller
        or (lambda *_args: {"is_supported": True, "aggregation_intent": "summary"}),
        now_provider=lambda: _BASE_NOW,
        demo_session_count=2,
        demo_rng_seed=42,
        frontend_dist_dir=None,
        telemetry_store=telemetry_store,
    )


def test_beacon_without_demo_cookie_creates_no_sandbox_and_records_nothing(tmp_path: Path) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    demo_dir = tmp_path / "demo_sessions"
    app = _make_demo_app(tmp_path, store)
    client = TestClient(app)

    res = client.post(
        "/api/telemetry/beacon",
        json={"active_seconds": 45, "events": [{"event_type": "tab_view", "target": "explore"}]},
        headers={"User-Agent": _BROWSER_UA},
    )
    assert res.status_code == 200
    assert res.json() == {"recorded": False}
    assert not demo_dir.exists() or list(demo_dir.glob("*.db")) == []
    assert store.get_dashboard_summary("all", now=_BASE_NOW).total_visits == 0
    store.close()


def test_demo_telemetry_records_visit_beacon_features_and_gemini_outcomes(tmp_path: Path) -> None:
    clear_nlq_cache()
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    app = _make_demo_app(tmp_path, store)
    client = TestClient(app, headers={"User-Agent": _BROWSER_UA})

    # 1. Initial bootstrap records visit with referrer domain only
    boot = client.get(
        "/api/bootstrap",
        headers={"Referer": "https://www.linkedin.com/feed/update/123?trk=test"},
    )
    assert boot.status_code == 200
    assert boot.json()["is_demo_mode"] is True

    # 2. Beacon records dwell time and tab/subtab events
    b1 = client.post(
        "/api/telemetry/beacon",
        json={
            "active_seconds": 95,
            "events": [
                {"event_type": "tab_view", "target": "log"},
                {"event_type": "tab_view", "target": "explore"},
                {"event_type": "subtab_view", "target": "explore:ask"},
            ],
            "landing_path": "/explore/ask?foo=bar",
        },
    )
    assert b1.status_code == 200
    assert b1.json() == {"recorded": True}

    # 3. Invalid target rejected by strict Pydantic allowlist (422)
    bad = client.post(
        "/api/telemetry/beacon",
        json={"active_seconds": 10, "events": [{"event_type": "tab_view", "target": "evil"}]},
    )
    assert bad.status_code == 422

    # 4. Server-authoritative feature actions
    preset = client.post("/api/nlq/presets/best_moon_phases")
    assert preset.status_code == 200

    sess = client.post(
        "/api/sessions",
        json={"lake_name": "Telemetry Lake", "starting_swim": "Point"},
    )
    assert sess.status_code == 201
    sid = sess.json()["id"]

    sw = client.post(f"/api/sessions/{sid}/stints/switch", json={"new_swim_name": "Reeds"})
    assert sw.status_code == 201

    catch = client.post(
        "/api/catches",
        json={
            "session_id": sid,
            "swim_name": "Reeds",
            "carp_type": "Mirror",
            "rod": "Left",
            "weight_grams": 12000,
        },
    )
    assert catch.status_code == 201

    export = client.get("/api/transfer/export")
    assert export.status_code == 200

    # 5. Gemini AI live, cached, and demo_limit_reached outcomes
    q1 = client.post("/api/nlq/ask", json={"question": "How did I do?"})
    assert q1.status_code == 200
    q1_cached = client.post("/api/nlq/ask", json={"question": "How did I do?"})
    assert q1_cached.status_code == 200
    assert q1_cached.json()["from_cache"] is True

    client.post("/api/nlq/ask", json={"question": "Question two?"})
    client.post("/api/nlq/ask", json={"question": "Question three?"})
    q4_limit = client.post("/api/nlq/ask", json={"question": "Question four?"})
    assert q4_limit.status_code == 429
    assert q4_limit.json()["error_code"] == "demo_limit_reached"

    summary = store.get_dashboard_summary("24h", now=_BASE_NOW)
    assert summary.total_visits == 1
    assert summary.avg_active_seconds == 95
    assert summary.referrer_breakdown[0].label == "linkedin.com"
    assert summary.nlq_preset_runs == 1
    assert summary.nlq_live_queries == 3
    assert summary.nlq_cached_queries == 1
    assert summary.nlq_limit_hits == 1

    feature_targets = {item.target for item in summary.feature_breakdown}
    assert {
        "nlq_preset:best_moon_phases",
        "session_started",
        "swim_switched",
        "catch_logged",
        "json_exported",
    }.issubset(feature_targets)
    store.close()


def test_bot_ua_opt_out_cookie_header_and_beacon_rate_limit(tmp_path: Path) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    session_store = VisitorSessionStore(demo_telemetry_ip_limit=2, demo_telemetry_window_seconds=600)
    app = _make_demo_app(tmp_path, store, session_store=session_store)

    # Bot User-Agent suppressed
    bot_client = TestClient(app, headers={"User-Agent": "LinkedInBot/1.0"})
    bot_client.get("/api/bootstrap")
    assert bot_client.post("/api/telemetry/beacon", json={"active_seconds": 30}).json() == {
        "recorded": False
    }

    # Opt-out cookie suppressed
    opt_client = TestClient(app, headers={"User-Agent": _BROWSER_UA})
    opt_client.cookies.set(NO_TELEMETRY_COOKIE_NAME, "1")
    opt_client.get("/api/bootstrap")
    assert opt_client.post("/api/telemetry/beacon", json={"active_seconds": 30}).json() == {
        "recorded": False
    }

    # Opt-out header suppressed
    hdr_client = TestClient(app, headers={"User-Agent": _BROWSER_UA, "X-Telemetry-Opt-Out": "1"})
    hdr_client.get("/api/bootstrap")
    assert hdr_client.post("/api/telemetry/beacon", json={"active_seconds": 30}).json() == {
        "recorded": False
    }

    assert store.get_dashboard_summary("all", now=_BASE_NOW).total_visits == 0

    # Per-IP beacon rate limit (2 allowed, 3rd returns recorded=False)
    real_client = TestClient(app, headers={"User-Agent": _BROWSER_UA})
    real_client.get("/api/bootstrap")
    assert real_client.post("/api/telemetry/beacon", json={"active_seconds": 10}).json() == {
        "recorded": True
    }
    assert real_client.post("/api/telemetry/beacon", json={"active_seconds": 20}).json() == {
        "recorded": True
    }
    assert real_client.post("/api/telemetry/beacon", json={"active_seconds": 30}).json() == {
        "recorded": False
    }
    assert store.get_dashboard_summary("all", now=_BASE_NOW).avg_active_seconds == 20
    store.close()


def test_live_test_and_locked_modes_record_zero_telemetry(tmp_path: Path) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")

    # 1. Private Lock Mode
    locked_app = _make_demo_app(tmp_path, store, public_demo=False, require_owner_auth=True)
    locked_client = TestClient(locked_app, headers={"User-Agent": _BROWSER_UA})
    assert locked_client.get("/api/bootstrap").json()["is_locked"] is True
    assert locked_client.post("/api/telemetry/beacon", json={"active_seconds": 10}).json() == {
        "recorded": False
    }

    # Unlock owner into Live Mode -> still zero telemetry
    unlock = locked_client.post("/api/auth/unlock", json={"passphrase": "owner-secret-pass"})
    assert unlock.status_code == 200
    assert locked_client.get("/api/bootstrap").json()["is_demo_mode"] is False
    sess = locked_client.post("/api/sessions", json={"lake_name": "Live Lake", "starting_swim": "A"})
    assert sess.status_code == 201
    assert locked_client.post("/api/telemetry/beacon", json={"active_seconds": 50}).json() == {
        "recorded": False
    }

    # Switch to Test Mode -> still zero telemetry
    assert locked_client.post("/api/dev-tools/environment", json={"mode": "test"}).status_code == 200
    assert locked_client.get("/api/bootstrap").json()["is_test_mode"] is True
    assert locked_client.post("/api/telemetry/beacon", json={"active_seconds": 50}).json() == {
        "recorded": False
    }

    assert store.get_dashboard_summary("all", now=_BASE_NOW).total_visits == 0
    store.close()


def test_broken_telemetry_store_never_breaks_demo_requests(tmp_path: Path) -> None:
    def broken_connector(_url: str, _token: str) -> Any:
        raise RuntimeError("Turso unreachable")

    cfg = TelemetryConfig(
        url="libsql://broken.turso.io",
        auth_token="fake-token",
        local_db_path=None,
        hash_salt=b"salt",
    )
    broken_store = TelemetryStore(cfg, turso_connector=broken_connector)
    app = _make_demo_app(tmp_path, broken_store)
    client = TestClient(app, headers={"User-Agent": _BROWSER_UA})

    assert client.get("/api/bootstrap").status_code == 200
    res = client.post("/api/telemetry/beacon", json={"active_seconds": 25})
    assert res.status_code == 200
    assert res.json() == {"recorded": False}


def test_demo_nlq_ip_rate_limit_is_logged(tmp_path: Path) -> None:
    clear_nlq_cache()
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    session_store = VisitorSessionStore(demo_nlq_ip_limit=1, demo_nlq_window_seconds=3600)
    app = _make_demo_app(tmp_path, store, session_store=session_store)
    client = TestClient(app, headers={"User-Agent": _BROWSER_UA})

    client.get("/api/bootstrap")
    assert client.post("/api/nlq/ask", json={"question": "First query?"}).status_code == 200
    blocked = client.post("/api/nlq/ask", json={"question": "Second distinct query?"})
    assert blocked.status_code == 429
    assert blocked.json()["error_code"] == "rate_limited"

    summary = store.get_dashboard_summary("24h", now=_BASE_NOW)
    assert summary.nlq_live_queries == 1
    assert summary.nlq_rate_limited == 1
    store.close()
