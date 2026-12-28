"""Headless end-to-end API journey, SPA/SW serving, and OpenAPI contract drift tests (Phase 11)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

from scripts.export_openapi import (
    DEFAULT_OPENAPI_PATH,
    build_openapi_schema,
    export_openapi,
    serialize_openapi_schema,
)
from src.api.app import FRONTEND_DIST_ENV_VAR, create_app
from src.api.session_store import (
    DEMO_SESSION_COOKIE_NAME,
    ENV_MODE_COOKIE_NAME,
    VisitorSessionStore,
)
from src.utils.auth import OWNER_TOKEN_COOKIE_NAME, AuthConfig, hash_passphrase
from src.utils.nlq import GeminiConfig, NLQQuerySpec, clear_nlq_cache
from src.utils.weather import clear_weather_cache


class _FakeJsonResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeJsonResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _make_png_bytes(size: tuple[int, int] = (240, 180)) -> bytes:
    img = Image.new("RGB", size, color=(27, 127, 92))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_weather_window_payload(base_now: datetime) -> dict[str, Any]:
    start_dt = base_now - timedelta(days=14)
    times: list[str] = []
    pressures: list[float] = []
    winds: list[float] = []
    wind_dirs: list[float] = []
    temps: list[float] = []
    for hr in range(22 * 24 + 12):
        cur = start_dt + timedelta(hours=hr)
        times.append(cur.strftime("%Y-%m-%dT%H:00"))
        pressures.append(1015.0 + (hr % 12) * 0.35)
        winds.append(9.5)
        wind_dirs.append(225.0)
        temps.append(18.0)
    return {
        "hourly": {
            "time": times,
            "pressure_msl": pressures,
            "wind_speed_10m": winds,
            "wind_direction_10m": wind_dirs,
            "temperature_2m": temps,
        }
    }


def test_full_api_angler_journey_e2e(tmp_path: Path) -> None:
    """Exercise the full HTTP API lifecycle end-to-end with zero live network calls."""
    clear_weather_cache()
    clear_nlq_cache()

    base_now = datetime(2026, 5, 20, 12, 0, tzinfo=UTC)
    pin = "bankside-e2e-passphrase"
    pin_hash = hash_passphrase(pin, iterations=1000)

    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    local_media = tmp_path / "media_local"

    def _fake_weather_opener(_req: Any, timeout: float = 0.0) -> _FakeJsonResponse:
        return _FakeJsonResponse(_build_weather_window_payload(base_now))

    nlq_calls = [0]

    def _fake_nlq_caller(
        _cfg: GeminiConfig,
        _system_prompt: str,
        _user_prompt: str,
        _timeout: float,
    ) -> NLQQuerySpec:
        nlq_calls[0] += 1
        return NLQQuerySpec(
            carp_type="Mirror",
            aggregation_intent="top_catches",
            sort_metric="max_weight",
            limit=5,
            recommended_chart="weight_distribution",
        )

    api = create_app(
        live_db_path=live_db,
        test_db_path=test_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        session_store=VisitorSessionStore(),
        auth_config_loader=lambda: AuthConfig(public_demo_enabled=True, pin_hash=pin_hash),
        weather_opener=_fake_weather_opener,
        nlq_config_loader=lambda: GeminiConfig(api_key="fake-test-key", model="gemini-3.5-flash-lite"),
        nlq_llm_caller=_fake_nlq_caller,
        now_provider=lambda: base_now,
        demo_session_count=1,
        demo_rng_seed=11,
        frontend_dist_dir=None,
    )

    with TestClient(api) as client:
        # 1. Health & Public Demo boot
        assert client.get("/api/health").json() == {"status": "ok"}

        boot_demo = client.get("/api/bootstrap")
        assert boot_demo.status_code == 200
        demo_payload = boot_demo.json()
        assert demo_payload["public_demo_enabled"] is True
        assert demo_payload["is_demo_mode"] is True
        assert demo_payload["demo_nlq_remaining"] == 3
        assert DEMO_SESSION_COOKIE_NAME in client.cookies

        demo_files_before = list(demo_dir.glob("demo_*.db"))
        assert len(demo_files_before) == 1

        # 2. Owner Unlock -> switches to Live Mode and cleans up the ephemeral Demo DB
        unlock = client.post("/api/auth/unlock", json={"passphrase": pin})
        assert unlock.status_code == 200
        assert unlock.json()["success"] is True
        assert unlock.json()["is_demo_mode"] is False
        assert OWNER_TOKEN_COOKIE_NAME in client.cookies
        assert not demo_files_before[0].exists()

        boot_live = client.get("/api/bootstrap")
        assert boot_live.status_code == 200
        assert boot_live.json()["is_demo_mode"] is False
        assert boot_live.json()["is_test_mode"] is False
        assert boot_live.json()["active_session"] is None

        # 3. Configure approximate lake coordinates (~1.1 km rounded) for weather & Conditions
        loc_res = client.put(
            "/api/lakes/locations/manual",
            json={"lake": "Pit 2", "latitude": 52.04321, "longitude": -0.75891},
        )
        assert loc_res.status_code == 200
        assert loc_res.json() == {"lake": "Pit 2", "latitude": 52.04, "longitude": -0.76}

        # 4. Start Session -> Active Session hydration -> Switch Swim -> Tackle Options
        start_res = client.post(
            "/api/sessions",
            json={
                "lake_name": "Pit 2",
                "starting_swim": "The Point",
                "start_time": "2026-05-20T06:00",
                "notes": "Calm spring morning",
            },
        )
        assert start_res.status_code == 201
        session_id = start_res.json()["id"]
        assert start_res.json()["active_stint"]["swim_name"] == "The Point"

        active_res = client.get("/api/sessions/active")
        assert active_res.status_code == 200
        assert active_res.json()["id"] == session_id

        switch_res = client.post(
            f"/api/sessions/{session_id}/stints/switch",
            json={"new_swim_name": "Becks", "switched_at": "2026-05-20T09:00"},
        )
        assert switch_res.status_code == 201
        becks_stint_id = switch_res.json()["id"]

        tackle_res = client.get("/api/tackle/options")
        assert tackle_res.status_code == 200
        assert "Pit 2" in tackle_res.json()["lakes"]

        # 5. Upload Catch Photo (PNG -> WebP) & verify private proxy + ETag/304 caching
        photo_up = client.post(
            "/api/photos",
            files={"file": ("catch.png", _make_png_bytes(), "image/png")},
        )
        assert photo_up.status_code == 201
        photo_key = photo_up.json()["photo_key"]

        photo_get = client.get(f"/api/photos/{photo_key}")
        assert photo_get.status_code == 200
        assert photo_get.headers["content-type"] == "image/webp"
        assert photo_get.headers["cache-control"] == "private, max-age=3600"
        etag = photo_get.headers["etag"]
        assert client.get(
            f"/api/photos/{photo_key}",
            headers={"If-None-Match": etag},
        ).status_code == 304

        # 6. Log Catch with photo + mocked Open-Meteo weather enrichment
        catch_res = client.post(
            "/api/catches",
            json={
                "session_id": session_id,
                "swim_stint_id": becks_stint_id,
                "swim_name": "Becks",
                "carp_type": "Mirror",
                "rod": "Right",
                "weight_grams": 14175,
                "caught_at": "2026-05-20T10:30",
                "bait": "Krill Wafter",
                "rig": "Ronnie Rig",
                "photo_key": photo_key,
                "notes": "Clean take on the margin spot",
            },
        )
        assert catch_res.status_code == 201
        catch_body = catch_res.json()["catch"]
        assert catch_body["photo_key"] == photo_key
        assert catch_body["air_pressure_hpa"] is not None
        assert catch_body["wind_direction"] == "SW"
        assert catch_body["moon_phase"]

        session_detail = client.get(f"/api/sessions/{session_id}")
        assert session_detail.status_code == 200
        assert len(session_detail.json()["stints"]) == 2
        assert len(session_detail.json()["catches"]) == 1

        # 7. Conditions & Spawning Radar
        cond_res = client.get("/api/conditions", params={"lake": "Pit 2", "day_offset": 0})
        assert cond_res.status_code == 200
        cond_body = cond_res.json()
        assert cond_body["configured"] is True
        assert cond_body["report"]["weather_available"] is True
        assert cond_body["report"]["spawning"]["likelihood"] in {
            "Low",
            "Moderate",
            "High",
            "Peak",
        }

        # 8. Analytics Snapshot + NLQ Preset + mocked NLQ Ask
        snap_res = client.get("/api/analytics/snapshot", params={"lake_name": "Pit 2"})
        assert snap_res.status_code == 200
        assert snap_res.json()["summary"]["total_catches"] == 1
        assert snap_res.json()["summary"]["personal_best_grams"] == 14175

        preset_res = client.post("/api/nlq/presets/top_swims", json={"primary_unit": "lb"})
        assert preset_res.status_code == 200
        assert preset_res.json()["source"] == "preset"
        assert preset_res.json()["total_matched"] == 1
        assert preset_res.json()["chart_kind"] is not None

        ask_res = client.post(
            "/api/nlq/ask",
            json={"question": "Show my biggest mirrors", "primary_unit": "lb"},
        )
        assert ask_res.status_code == 200
        assert ask_res.json()["source"] == "ai"
        assert ask_res.json()["total_matched"] == 1
        assert nlq_calls[0] == 1

        # 9. Offline Context & Offline Queue Sync (bankside catch replay)
        off_ctx = client.get("/api/offline/context", params={"primary_unit": "lb"})
        assert off_ctx.status_code == 200
        assert off_ctx.json()["enabled"] is True
        assert off_ctx.json()["context"]["active_session"]["lake_name"] == "Pit 2"

        sync_res = client.post(
            "/api/offline/sync",
            json={
                "events": [
                    {
                        "event_id": "evt-e2e-1",
                        "type": "catch",
                        "created_at": "2026-05-20T11:15",
                        "lake_name": "Pit 2",
                        "swim_name": "Becks",
                        "carp_type": "Common",
                        "rod": "Left",
                        "weight_grams": 10200,
                        "caught_at": "2026-05-20T11:15",
                        "bait": "Cell 15mm",
                        "rig": "Chod Rig",
                    }
                ]
            },
        )
        assert sync_res.status_code == 200
        assert sync_res.json()["clearable_event_ids"] == ["evt-e2e-1"]
        assert len(sync_res.json()["synced"]) == 1

        # 10. v2.1 JSON Export from Live -> switch to Test Mode -> Preview & Atomic Import
        export_res = client.get("/api/transfer/export")
        assert export_res.status_code == 200
        bundle = export_res.json()
        assert bundle["format_version"] == "2.1"
        assert bundle["source"] == "fishing_tracker_pwa_v2"
        assert len(bundle["sessions"]) == 1
        assert len(bundle["sessions"][0]["catches"]) == 2

        env_test = client.post("/api/dev-tools/environment", json={"mode": "test"})
        assert env_test.status_code == 200
        assert env_test.json()["mode"] == "test"
        assert client.cookies.get(ENV_MODE_COOKIE_NAME) == "test"

        preview_res = client.post(
            "/api/transfer/preview",
            json={"payload": bundle, "mode": "append"},
        )
        assert preview_res.status_code == 200
        assert preview_res.json()["is_valid"] is True
        assert preview_res.json()["needs_backup_prompt"] is False
        assert preview_res.json()["catch_count"] == 2

        import_res = client.post(
            "/api/transfer/import",
            json={
                "payload": bundle,
                "mode": "append",
                "deflagged_catch_refs": [],
                "confirm_replace": False,
                "backup_acknowledged": False,
            },
        )
        assert import_res.status_code == 200
        assert import_res.json()["sessions_inserted"] == 1
        assert import_res.json()["catches_inserted"] == 2

        env_live = client.post("/api/dev-tools/environment", json={"mode": "live"})
        assert env_live.status_code == 200
        assert env_live.json()["mode"] == "live"

        # 11. Owner Lock -> clears cookies and returns visitor cleanly to Demo Mode
        lock_res = client.post("/api/auth/lock")
        assert lock_res.status_code == 200
        assert lock_res.json()["is_demo_mode"] is True

        boot_relocked = client.get("/api/bootstrap")
        assert boot_relocked.status_code == 200
        assert boot_relocked.json()["is_demo_mode"] is True


def test_root_service_worker_and_spa_static_serving(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Verify /sw.js headers, SPA static/fallback routing, 404 boundaries, traversal block, and /docs."""
    # 1. Default API-only mode (frontend_dist_dir=None): serves repo static/sw.js, no SPA catch-all
    api_only = create_app(
        live_db_path=tmp_path / "api_only.db",
        test_db_path=tmp_path / "api_only_test.db",
        demo_dir=tmp_path / "demo_only",
        auth_config_loader=lambda: AuthConfig(public_demo_enabled=False, pin_hash=None),
        frontend_dist_dir=None,
    )
    with TestClient(api_only) as client:
        sw_get = client.get("/sw.js")
        assert sw_get.status_code == 200
        assert sw_get.headers["content-type"].startswith("application/javascript")
        assert sw_get.headers["service-worker-allowed"] == "/"
        assert sw_get.headers["cache-control"] == "no-cache, no-store, must-revalidate"
        assert "dad-fishing-pwa" in sw_get.text

        sw_head = client.head("/sw.js")
        assert sw_head.status_code == 200
        assert sw_head.headers["service-worker-allowed"] == "/"

        assert client.get("/sessions/42").status_code == 404

    # Missing sw.js in an empty static_dir -> clean JSON 404
    missing_sw_api = create_app(
        live_db_path=tmp_path / "no_sw.db",
        test_db_path=tmp_path / "no_sw_test.db",
        demo_dir=tmp_path / "demo_no_sw",
        auth_config_loader=lambda: AuthConfig(public_demo_enabled=False, pin_hash=None),
        frontend_dist_dir=None,
        static_dir=tmp_path / "empty_static",
    )
    with TestClient(missing_sw_api) as client:
        missing_sw = client.get("/sw.js")
        assert missing_sw.status_code == 404
        assert "detail" in missing_sw.json()

    # 2. Active SPA mode with built frontend_dist_dir (and a sibling secret file outside dist)
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_OUTSIDE_DIST", encoding="utf-8")

    dist_dir = tmp_path / "frontend_dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)

    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'>SPA</div></body></html>",
        encoding="utf-8",
    )
    (dist_dir / "sw.js").write_text("// built-spa-sw-v2\n", encoding="utf-8")
    (dist_dir / "manifest.json").write_text('{"name":"Dad Catch Log SPA"}', encoding="utf-8")
    (dist_dir / "manifest.webmanifest").write_text('{"name":"Carp Radar"}', encoding="utf-8")
    (assets_dir / "app-abc123.js").write_text("console.log('spa');\n", encoding="utf-8")

    # Symlink inside dist pointing outside dist (must be rejected by resolve().is_relative_to())
    escape_link = dist_dir / "escape.txt"
    try:
        os.symlink(secret_file, escape_link)
        symlink_created = True
    except OSError:
        symlink_created = False

    # Verify FRONTEND_DIST_DIR env var auto-detection when frontend_dist_dir is omitted
    monkeypatch.setenv(FRONTEND_DIST_ENV_VAR, str(dist_dir))
    spa_api = create_app(
        live_db_path=tmp_path / "spa.db",
        test_db_path=tmp_path / "spa_test.db",
        demo_dir=tmp_path / "demo_spa",
        auth_config_loader=lambda: AuthConfig(public_demo_enabled=False, pin_hash=None),
    )

    with TestClient(spa_api) as client:
        # /sw.js prefers frontend_dist/sw.js with exact root scope & no-cache headers
        sw_res = client.get("/sw.js")
        assert sw_res.status_code == 200
        assert "// built-spa-sw-v2" in sw_res.text
        assert sw_res.headers["service-worker-allowed"] == "/"
        assert sw_res.headers["cache-control"] == "no-cache, no-store, must-revalidate"

        # Root and deep client routes serve index.html with no-cache
        for spa_route in ("/", "/sessions", "/sessions/42", "/conditions"):
            page = client.get(spa_route)
            assert page.status_code == 200
            assert "<div id='root'>SPA</div>" in page.text
            assert page.headers["cache-control"] == "no-cache"

        # Root static files serve directly (not index.html)
        manifest = client.get("/manifest.json")
        assert manifest.status_code == 200
        assert manifest.json() == {"name": "Dad Catch Log SPA"}

        webmanifest = client.get("/manifest.webmanifest")
        assert webmanifest.status_code == 200
        assert webmanifest.headers["content-type"].startswith("application/manifest+json")
        assert webmanifest.json() == {"name": "Carp Radar"}

        # Hashed /assets/* bundles serve with 1-year immutable caching
        bundle = client.get("/assets/app-abc123.js")
        assert bundle.status_code == 200
        assert "console.log('spa');" in bundle.text
        assert "immutable" in bundle.headers["cache-control"]

        # Missing /assets/* and unknown /api/* return genuine 404s (never index.html!)
        missing_asset = client.get("/assets/missing.js")
        assert missing_asset.status_code == 404
        assert "<div id='root'>SPA</div>" not in missing_asset.text

        for bad_api in ("/api", "/api/unknown", "/api/sessions/nonexistent/route"):
            res = client.get(bad_api)
            assert res.status_code == 404
            assert "detail" in res.json()

        # Directory traversal & symlink escapes never leak sibling secret.txt
        for raw_traversal in ("/%2e%2e/secret.txt", "/nested/..\\secret.txt"):
            res = client.get(raw_traversal)
            assert "TOP_SECRET_OUTSIDE_DIST" not in res.text
            assert res.status_code == 404

        # Normalized client-side /../secret.txt never leaks secret.txt either
        norm_res = client.get("/../secret.txt")
        assert "TOP_SECRET_OUTSIDE_DIST" not in norm_res.text

        if symlink_created:
            sym_res = client.get("/escape.txt")
            assert "TOP_SECRET_OUTSIDE_DIST" not in sym_res.text

        # Built-in FastAPI /docs & /openapi.json still work, and SW/SPA routes are hidden from OpenAPI
        assert client.get("/docs").status_code == 200
        openapi_res = client.get("/openapi.json")
        assert openapi_res.status_code == 200
        openapi_paths = openapi_res.json()["paths"]
        assert "/api/health" in openapi_paths
        assert "/sw.js" not in openapi_paths
        assert "/{full_path}" not in openapi_paths

        # Removing dist/sw.js falls back cleanly to static/sw.js
        (dist_dir / "sw.js").unlink()
        sw_fallback = client.get("/sw.js")
        assert sw_fallback.status_code == 200
        assert "dad-fishing-pwa" in sw_fallback.text

    # 3. Production SPA mode (docs disabled) returns true JSON 404s for docs/OpenAPI routes
    # instead of falling through to index.html, while real client routes still serve SPA HTML.
    prod_spa_api = create_app(
        live_db_path=tmp_path / "prod_spa.db",
        test_db_path=tmp_path / "prod_spa_test.db",
        demo_dir=tmp_path / "demo_prod_spa",
        auth_config_loader=lambda: AuthConfig(public_demo_enabled=True, pin_hash=None),
        frontend_dist_dir=dist_dir,
    )
    with TestClient(prod_spa_api) as client:
        for disabled_path in ("/docs", "/docs/", "/redoc", "/openapi.json"):
            res = client.get(disabled_path)
            assert res.status_code == 404, (disabled_path, res.status_code)
            assert "detail" in res.json(), disabled_path
        spa_page = client.get("/sessions")
        assert spa_page.status_code == 200
        assert "<div id='root'>SPA</div>" in spa_page.text


def test_openapi_export_contract_and_drift_guard(tmp_path: Path) -> None:
    """Verify docs/openapi.json stays in sync with FastAPI routes and scripts/export_openapi.py works."""
    assert DEFAULT_OPENAPI_PATH.is_file(), (
        "docs/openapi.json is missing. Run `uv run python scripts/export_openapi.py`."
    )

    # Byte-for-byte drift guard between checked-in docs/openapi.json and live FastAPI schema
    expected_json = serialize_openapi_schema()
    actual_json = DEFAULT_OPENAPI_PATH.read_text(encoding="utf-8")
    assert actual_json == expected_json, (
        "docs/openapi.json has drifted from src/api/app.py. "
        "Run `uv run python scripts/export_openapi.py` and commit the updated schema."
    )

    schema = build_openapi_schema()
    assert str(schema.get("openapi", "")).startswith("3.1")
    paths = set(schema["paths"].keys())
    required_paths = {
        "/api/health",
        "/api/bootstrap",
        "/api/auth/unlock",
        "/api/auth/lock",
        "/api/sessions",
        "/api/sessions/active",
        "/api/catches",
        "/api/tackle/options",
        "/api/photos",
        "/api/photos/{photo_key}",
        "/api/conditions/lakes",
        "/api/conditions",
        "/api/analytics/snapshot",
        "/api/analytics/compare",
        "/api/nlq/presets",
        "/api/nlq/ask",
        "/api/offline/context",
        "/api/offline/sync",
        "/api/dev-tools/status",
        "/api/dev-tools/environment",
        "/api/dev-tools/sandbox/seed",
        "/api/dev-tools/sandbox/clear",
        "/api/dev-tools/weather/backfill",
        "/api/transfer/export",
        "/api/transfer/preview",
        "/api/transfer/apply-anomalies",
        "/api/transfer/import",
    }
    assert required_paths.issubset(paths)
    assert "/sw.js" not in paths
    assert "/{full_path}" not in paths

    # CLI check mode passes on docs/openapi.json and fails on missing or stale files
    assert export_openapi(DEFAULT_OPENAPI_PATH, check=True) == 0

    missing_out = tmp_path / "missing_openapi.json"
    assert export_openapi(missing_out, check=True) == 1

    assert export_openapi(missing_out, check=False) == 0
    assert export_openapi(missing_out, check=True) == 0

    missing_out.write_text('{"stale": true}\n', encoding="utf-8")
    assert export_openapi(missing_out, check=True) == 1
