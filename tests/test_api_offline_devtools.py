"""Headless FastAPI TestClient suite for Phase 10 (Offline Sync Bridge & Dev Tools / Transfer)."""

from __future__ import annotations

import ast
import io
import json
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
from src.database.db import (
    count_catches,
    count_sessions,
    end_session,
    get_all_sessions,
    get_catches_missing_environment,
    init_db,
    log_catch,
    query_catches,
    start_session,
    upsert_lake_location,
)
from src.utils import nlq as nlq_module
from src.utils import weather as weather_module
from src.utils.auth import AuthConfig, hash_passphrase
from src.utils.nlq import GeminiConfig, NLQQuerySpec, clear_nlq_cache
from src.utils.weather import clear_weather_cache

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None


def _make_fake_weather_opener(calls: list[str] | None = None):
    def _opener(req: Any, timeout: float = 3.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if calls is not None:
            calls.append(url)
        return _FakeHTTPResponse(
            {
                "hourly": {
                    "time": [
                        "2026-06-10T06:00",
                        "2026-06-10T07:00",
                        "2026-06-10T08:00",
                        "2026-06-10T09:00",
                        "2026-06-10T10:00",
                        "2026-06-10T11:00",
                        "2026-06-10T12:00",
                    ],
                    "temperature_2m": [14.0, 14.5, 15.0, 15.8, 16.2, 16.8, 17.5],
                    "pressure_msl": [1010.0, 1010.4, 1010.9, 1011.5, 1012.0, 1012.6, 1013.2],
                    "wind_speed_10m": [8.0, 8.2, 8.5, 9.0, 9.2, 9.5, 10.0],
                    "wind_direction_10m": [225.0, 225.0, 225.0, 225.0, 225.0, 225.0, 225.0],
                }
            }
        )

    return _opener


def _make_tiny_png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(27, 127, 92)).save(buf, format="PNG")
    return buf.getvalue()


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
    weather_opener: Any = None,
    nlq_config: GeminiConfig | None = None,
    nlq_llm_caller: Any = None,
    now_box: list[datetime] | None = None,
    demo_session_count: int = 2,
    demo_rng_seed: int = 17,
):
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    local_media_dir = tmp_path / "media_local"

    api = create_app(
        live_db_path=live_db,
        test_db_path=test_db,
        demo_dir=demo_dir,
        local_media_dir=local_media_dir,
        session_store=VisitorSessionStore(),
        auth_config_loader=lambda: AuthConfig(
            public_demo_enabled=public_demo_enabled,
            pin_hash=pin_hash,
        ),
        weather_opener=weather_opener,
        nlq_config_loader=lambda: nlq_config,
        nlq_llm_caller=nlq_llm_caller,
        now_provider=(lambda: now_box[0]) if now_box is not None else None,
        demo_session_count=demo_session_count,
        demo_rng_seed=demo_rng_seed,
    )
    return api, live_db, test_db, demo_dir, local_media_dir


def test_offline_context_and_chronological_sync(tmp_path: Path) -> None:
    """Verify Demo zero-DB offline context, 403 Demo sync, chronological replay, and partial failures."""
    clear_weather_cache()
    now_box = [datetime(2026, 6, 10, 14, 0, tzinfo=UTC)]
    weather_calls: list[str] = []

    # 1. Public Demo Mode: GET /api/offline/context -> 200 {enabled: false, context: null}, POST /sync -> 403
    demo_api, *_ = _build_api(
        tmp_path / "demo_case",
        public_demo_enabled=True,
        pin_hash=hash_passphrase("carp-pin"),
        now_box=now_box,
    )
    with TestClient(demo_api) as demo_client:
        ctx_resp = demo_client.get("/api/offline/context")
        assert ctx_resp.status_code == 200
        assert ctx_resp.json() == {"enabled": False, "context": None}
        assert DEMO_SESSION_COOKIE_NAME in demo_client.cookies

        sync_resp = demo_client.post("/api/offline/sync", json={"events": []})
        assert sync_resp.status_code == 403

    # 2. Live Mode: context snapshot + out-of-order sync + weather enrichment + duplicate + partial failure
    api, live_db, *_ = _build_api(
        tmp_path / "live_case",
        public_demo_enabled=False,
        weather_opener=_make_fake_weather_opener(weather_calls),
        now_box=now_box,
    )
    init_db(live_db, force=True)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=live_db)

    with TestClient(api) as client:
        # Empty DB context snapshot
        initial_ctx = client.get("/api/offline/context", params={"primary_unit": "kg"})
        assert initial_ctx.status_code == 200
        initial_body = initial_ctx.json()
        assert initial_body["enabled"] is True
        assert initial_body["context"]["active_session"] is None
        assert initial_body["context"]["primary_unit"] == "kg"
        assert initial_body["context"]["updated_at"] == "2026-06-10T14:00:00+00:00"

        # Mixed out-of-order batch: catch (valid), duplicate catch, malformed catch, start, switch, end
        events = [
            {
                "event_id": "evt_catch_1",
                "type": "catch",
                "timestamp": "2026-06-10T12:00:00+00:00",
                "lake_name": "Pit 2",
                "swim_name": "Becks",
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 11340,
                "bait": "Cell Boilie",
                "rig": "Ronnie Rig",
            },
            {
                "event_id": "evt_catch_dup",
                "type": "catch",
                "timestamp": "2026-06-10T12:00:00+00:00",
                "lake_name": "Pit 2",
                "swim_name": "Becks",
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 11340,
            },
            {
                "event_id": "evt_bad_catch",
                "type": "catch",
                "timestamp": "not-a-timestamp",
                "carp_type": "Common",
                "rod": "Right",
                "weight_grams": 9000,
            },
            {
                "event_id": "evt_start",
                "type": "start_session",
                "timestamp": "2026-06-10T08:00:00+00:00",
                "lake_name": "Pit 2",
                "swim_name": "The Point",
            },
            {
                "event_id": "evt_switch",
                "type": "switch_swim",
                "timestamp": "2026-06-10T10:30:00+00:00",
                "lake_name": "Pit 2",
                "swim_name": "Becks",
            },
            {
                "event_id": "evt_end",
                "type": "end_session",
                "timestamp": "2026-06-10T13:30:00+00:00",
            },
        ]
        sync_res = client.post("/api/offline/sync", json={"events": events})
        assert sync_res.status_code == 200
        body = sync_res.json()

        assert body["total_received"] == 6
        assert body["synced_count"] == 4
        assert body["duplicate_count"] == 1
        assert body["failed_count"] == 1
        assert body["has_activity"] is True

        # Only verified synced + duplicate IDs are clearable; bad catch stays queued
        assert set(body["clearable_event_ids"]) == {
            "evt_start",
            "evt_switch",
            "evt_catch_1",
            "evt_catch_dup",
            "evt_end",
        }
        assert "evt_bad_catch" not in body["clearable_event_ids"]
        assert body["failed"][0]["event_id"] == "evt_bad_catch"
        assert body["failed"][0]["carp_type"] == "Common"
        assert body["failed"][0]["weight_grams"] == 9000

        # Verify catch saved on switched swim with weather enrichment
        synced_catches = [item for item in body["synced"] if item["event_type"] == "catch"]
        assert len(synced_catches) == 1
        assert synced_catches[0]["weather_enriched"] is True
        assert synced_catches[0]["weight_grams"] == 11340
        assert len(weather_calls) == 1

        saved_catches = query_catches(db_path=live_db)
        assert len(saved_catches) == 1
        assert saved_catches[0]["swim_name"] == "Becks"
        assert saved_catches[0]["air_pressure_hpa"] == 1013.2
        assert saved_catches[0]["pressure_trend"] == "Rising"

        # Context snapshot now reflects known tackle from synced catch
        after_ctx = client.get("/api/offline/context")
        assert after_ctx.status_code == 200
        ctx_data = after_ctx.json()["context"]
        assert "Pit 2" in ctx_data["known_lakes"]
        assert "Cell Boilie" in ctx_data["known_baits"]
        assert "Ronnie Rig" in ctx_data["known_rigs"]

        # Safety cap: >500 events rejected with 422
        oversized = client.post(
            "/api/offline/sync",
            json={"events": [{"event_id": f"e{i}"} for i in range(501)]},
        )
        assert oversized.status_code == 422


def test_dev_tools_status_environment_switch_and_weather_backfill(tmp_path: Path) -> None:
    """Verify Demo masking & 403 locks, Live<->Test cookie switch + cache flush, and weather backfill."""
    clear_nlq_cache()
    clear_weather_cache()
    now_box = [datetime(2026, 6, 10, 14, 0, tzinfo=UTC)]
    weather_calls: list[str] = []
    passphrase = "owner-secret-passphrase"
    gemini_cfg = GeminiConfig(api_key="AIzaFakeKey123", model="gemini-3.5-flash-lite")

    api, live_db, test_db, *_ = _build_api(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=hash_passphrase(passphrase),
        weather_opener=_make_fake_weather_opener(weather_calls),
        nlq_config=gemini_cfg,
        now_box=now_box,
    )

    with TestClient(api) as client:
        # 1. Demo Mode status is masked and mutations are locked (403)
        demo_status = client.get("/api/dev-tools/status")
        assert demo_status.status_code == 200
        ds = demo_status.json()
        assert ds["is_demo_mode"] is True
        assert ds["environment_label"] == "Demo"
        assert "Isolated Demo Sandbox" in ds["storage_status"]
        assert "Isolated Demo Sandbox" in ds["media_status"]
        assert "AIzaFakeKey123" not in ds["nlq_status"]
        assert ds["capabilities"] == {
            "can_switch_environment": False,
            "can_mutate_sandbox": True,
            "can_run_weather_backfill": False,
            "can_import": False,
        }

        assert client.post("/api/dev-tools/environment", json={"mode": "live"}).status_code == 403
        assert client.post("/api/dev-tools/weather/backfill").status_code == 403

        # 2. Unlock Live Mode
        unlock = client.post("/api/auth/unlock", json={"passphrase": passphrase})
        assert unlock.status_code == 200
        init_db(live_db, force=True)

        # Seed a Live catch missing weather + lake coordinates
        sid = start_session("Pit 2", "The Point", start_time="2026-06-10T06:00:00Z", db_path=live_db)
        log_catch(
            sid,
            "Pit 2",
            "The Point",
            "Mirror",
            "Middle",
            12500,
            caught_at="2026-06-10T12:00:00Z",
            db_path=live_db,
        )
        end_session(sid, end_time="2026-06-10T13:00:00Z", db_path=live_db)
        upsert_lake_location("Pit 2", 52.04, -0.76, db_path=live_db)

        live_status = client.get("/api/dev-tools/status").json()
        assert live_status["is_demo_mode"] is False
        assert live_status["is_test_mode"] is False
        assert live_status["environment_label"] == "Live"
        assert live_status["session_count"] == 1
        assert live_status["catch_count"] == 1
        assert live_status["is_empty"] is False
        assert live_status["missing_weather_count"] == 1
        assert live_status["capabilities"] == {
            "can_switch_environment": True,
            "can_mutate_sandbox": False,
            "can_run_weather_backfill": True,
            "can_import": True,
        }

        # 3. Populate in-memory caches and switch Live -> Test -> verify cookie + cache flush
        nlq_module._TRANSLATION_CACHE[("scope", "q")] = (9999999999.0, object())  # type: ignore[assignment]
        weather_module._CATCH_WEATHER_CACHE[("k",)] = (9999999999.0, {})

        sw_test = client.post("/api/dev-tools/environment", json={"mode": "test"})
        assert sw_test.status_code == 200
        assert client.cookies.get(ENV_MODE_COOKIE_NAME) == "test"
        assert "httponly" in sw_test.headers.get("set-cookie", "").lower()
        assert sw_test.json()["mode"] == "test"
        assert sw_test.json()["status"]["is_test_mode"] is True
        assert sw_test.json()["status"]["is_empty"] is True
        assert sw_test.json()["status"]["capabilities"]["can_mutate_sandbox"] is True
        assert len(nlq_module._TRANSLATION_CACHE) == 0
        assert len(weather_module._CATCH_WEATHER_CACHE) == 0

        # 4. Switch back Test -> Live and run mocked weather backfill
        sw_live = client.post("/api/dev-tools/environment", json={"mode": "live"})
        assert sw_live.status_code == 200
        assert client.cookies.get(ENV_MODE_COOKIE_NAME) == "live"
        assert sw_live.json()["status"]["session_count"] == 1

        bf = client.post("/api/dev-tools/weather/backfill")
        assert bf.status_code == 200
        bf_body = bf.json()
        assert bf_body["total_candidates"] == 1
        assert bf_body["weather_updated"] == 1
        assert bf_body["moon_updated"] == 1
        assert bf_body["failed_weather"] == 0
        assert bf_body["api_calls"] == 1
        assert "Updated weather for 1 catch(es)" in bf_body["summary"]
        assert len(weather_calls) == 1
        assert len(get_catches_missing_environment(db_path=live_db)) == 0
        assert client.get("/api/dev-tools/status").json()["missing_weather_count"] == 0


def test_sandbox_seed_clear_guards_and_demo_isolation(tmp_path: Path) -> None:
    """Verify Live 403 guard, Test seed/clear + photo/cache cleanup, and Demo quota/visitor isolation."""
    clear_nlq_cache()
    clear_weather_cache()
    now_box = [datetime(2026, 6, 10, 14, 0, tzinfo=UTC)]
    passphrase = "owner-secret-passphrase"
    gemini_cfg = GeminiConfig(api_key="AIzaFakeKey123", model="gemini-3.5-flash-lite")

    def _fake_llm(*_args: Any) -> NLQQuerySpec:
        return NLQQuerySpec(
            is_supported=True,
            aggregation_intent="summary",
            carp_type="Mirror",
            sort_metric="count",
            recommended_chart="weight_distribution",
        )

    api, live_db, test_db, demo_dir, local_media_dir = _build_api(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=hash_passphrase(passphrase),
        nlq_config=gemini_cfg,
        nlq_llm_caller=_fake_llm,
        now_box=now_box,
        demo_session_count=2,
        demo_rng_seed=42,
    )

    # 1. Owner Live Mode: seed & clear MUST be 403 and never touch Live rows
    with TestClient(api) as owner_client:
        assert owner_client.post("/api/auth/unlock", json={"passphrase": passphrase}).status_code == 200
        init_db(live_db, force=True)
        sid = start_session("Pit 2", "The Point", start_time="2026-06-01T08:00:00Z", db_path=live_db)
        end_session(sid, end_time="2026-06-01T18:00:00Z", db_path=live_db)

        assert owner_client.post("/api/dev-tools/sandbox/seed").status_code == 403
        assert owner_client.post("/api/dev-tools/sandbox/clear").status_code == 403
        assert count_sessions(db_path=live_db) == 1

        # 2. Owner Test Mode: seed & clear work, remove local test media, and flush global caches
        assert owner_client.post("/api/dev-tools/environment", json={"mode": "test"}).status_code == 200
        up_test = owner_client.post(
            "/api/photos",
            files={"file": ("carp.png", _make_tiny_png_bytes(), "image/png")},
        )
        assert up_test.status_code == 201
        test_media_root = local_media_dir / "test"
        assert any(test_media_root.rglob("*.webp"))

        nlq_module._TRANSLATION_CACHE[("test_sentinel", "q")] = (9999999999.0, object())  # type: ignore[assignment]
        seeded = owner_client.post("/api/dev-tools/sandbox/seed")
        assert seeded.status_code == 200
        s_body = seeded.json()
        assert s_body["action"] == "seed"
        assert s_body["sessions_inserted"] == 2
        assert s_body["status"]["session_count"] == 2
        assert not test_media_root.exists()
        assert len(nlq_module._TRANSLATION_CACHE) == 0

        cleared = owner_client.post("/api/dev-tools/sandbox/clear")
        assert cleared.status_code == 200
        assert cleared.json()["action"] == "clear"
        assert cleared.json()["status"]["is_empty"] is True
        assert count_sessions(db_path=test_db) == 0
        # Live DB remained 100% untouched throughout
        assert count_sessions(db_path=live_db) == 1

    # 3. Demo Mode: Visitor A seed/clear cleans only Visitor A, keeps global caches & 3-question AI counter
    with TestClient(api) as visitor_a, TestClient(api) as visitor_b:
        boot_a = visitor_a.get("/api/bootstrap").json()
        boot_b = visitor_b.get("/api/bootstrap").json()
        assert boot_a["is_demo_mode"] is True
        assert boot_b["is_demo_mode"] is True

        status_b_before = visitor_b.get("/api/dev-tools/status").json()
        assert status_b_before["session_count"] == 2

        # Visitor A consumes 1 of 3 AI questions
        ask_res = visitor_a.post("/api/nlq/ask", json={"question": "Show my mirror carp"})
        assert ask_res.status_code == 200
        assert ask_res.json()["demo_remaining"] == 2

        # Visitor A uploads a Demo photo
        up_a = visitor_a.post(
            "/api/photos",
            files={"file": ("demo_carp.png", _make_tiny_png_bytes(), "image/png")},
        )
        assert up_a.status_code == 201
        photo_key_a = up_a.json()["photo_key"]
        assert visitor_a.get(f"/api/photos/{photo_key_a}").status_code == 200

        # Sentinel in global cache should NOT be wiped by Demo Clear/Seed
        nlq_module._TRANSLATION_CACHE[("live_sentinel", "q")] = (9999999999.0, object())  # type: ignore[assignment]

        clear_a = visitor_a.post("/api/dev-tools/sandbox/clear")
        assert clear_a.status_code == 200
        assert clear_a.json()["status"]["is_empty"] is True
        assert visitor_a.get(f"/api/photos/{photo_key_a}").status_code == 404
        assert ("live_sentinel", "q") in nlq_module._TRANSLATION_CACHE
        # Visitor A's AI quota counter is preserved
        assert visitor_a.get("/api/bootstrap").json()["demo_nlq_remaining"] == 2
        # Visitor B's sandbox is completely unaffected
        assert visitor_b.get("/api/dev-tools/status").json()["session_count"] == 2

        seed_a = visitor_a.post("/api/dev-tools/sandbox/seed")
        assert seed_a.status_code == 200
        assert seed_a.json()["sessions_inserted"] == 2
        assert seed_a.json()["status"]["session_count"] == 2
        assert ("live_sentinel", "q") in nlq_module._TRANSLATION_CACHE
        assert visitor_a.get("/api/bootstrap").json()["demo_nlq_remaining"] == 2


def test_transfer_export_filters_backup_and_demo_cookie(tmp_path: Path) -> None:
    """Verify v2.1 export headers, Demo cookie preservation, date normalization, and backup=true."""
    now_box = [datetime(2026, 6, 15, 9, 30, 0, tzinfo=UTC)]

    # 1. Demo Export preserves cookie and uses Demo source + filename
    demo_api, *_ = _build_api(
        tmp_path / "demo_export",
        public_demo_enabled=True,
        pin_hash=hash_passphrase("carp-pin"),
        now_box=now_box,
        demo_session_count=1,
    )
    with TestClient(demo_api) as demo_client:
        exp = demo_client.get("/api/transfer/export")
        assert exp.status_code == 200
        assert DEMO_SESSION_COOKIE_NAME in demo_client.cookies
        assert "fishing_demo_backup_20260615_093000.json" in exp.headers["content-disposition"]
        demo_bundle = exp.json()
        assert demo_bundle["format_version"] == "2.1"
        assert demo_bundle["source"] == "fishing_tracker_pwa_v2_demo_export"
        assert len(demo_bundle["sessions"]) == 1

    # 2. Live Export filtering + date-only expansion + backup=true unfiltered override
    api, live_db, *_ = _build_api(
        tmp_path / "live_export",
        public_demo_enabled=False,
        now_box=now_box,
    )
    init_db(live_db, force=True)
    s1 = start_session("Pit 2", "The Point", start_time="2026-06-01T18:00:00Z", db_path=live_db)
    end_session(s1, end_time="2026-06-02T10:00:00Z", db_path=live_db)
    s2 = start_session("Meadow Mere", "Lilies", start_time="2026-06-10T15:30:00Z", db_path=live_db)
    end_session(s2, end_time="2026-06-11T09:00:00Z", db_path=live_db)

    with TestClient(api) as client:
        full = client.get("/api/transfer/export")
        assert full.status_code == 200
        assert "fishing_live_backup_20260615_093000.json" in full.headers["content-disposition"]
        assert full.json()["source"] == "fishing_tracker_pwa_v2"
        assert len(full.json()["sessions"]) == 2

        by_lake = client.get("/api/transfer/export", params={"lake_name": "Pit 2"})
        assert by_lake.status_code == 200
        assert [s["lake_name"] for s in by_lake.json()["sessions"]] == ["Pit 2"]

        # Plain YYYY-MM-DD to_dt includes session logged at 15:30 on that same day
        by_date = client.get(
            "/api/transfer/export",
            params={"from_dt": "2026-06-10", "to_dt": "2026-06-10"},
        )
        assert by_date.status_code == 200
        assert [s["lake_name"] for s in by_date.json()["sessions"]] == ["Meadow Mere"]

        by_id = client.get("/api/transfer/export", params={"session_ids": [s1]})
        assert by_id.status_code == 200
        assert [s["lake_name"] for s in by_id.json()["sessions"]] == ["Pit 2"]

        # backup=true ignores filters and emits *_live_backup source
        pre_backup = client.get(
            "/api/transfer/export",
            params={"lake_name": "Pit 2", "backup": "true"},
        )
        assert pre_backup.status_code == 200
        assert pre_backup.json()["source"] == "fishing_tracker_pwa_v2_live_backup"
        assert len(pre_backup.json()["sessions"]) == 2

        # Invalid date bound returns 400
        bad_date = client.get("/api/transfer/export", params={"from_dt": "not-a-date"})
        assert bad_date.status_code == 400


def test_transfer_preview_anomalies_deflag_and_import_roundtrip(tmp_path: Path) -> None:
    """Verify Demo 403 locks, preview errors/anomalies, inline edit, safety gates, deflag, and import."""
    clear_nlq_cache()
    passphrase = "owner-secret-passphrase"
    api, live_db, test_db, *_ = _build_api(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=hash_passphrase(passphrase),
    )

    # 1. Demo Mode blocks preview, apply-anomalies, and import with 403
    with TestClient(api) as demo_client:
        dummy = {"format_version": "2.1", "sessions": []}
        assert demo_client.post("/api/transfer/preview", json={"payload": dummy}).status_code == 403
        assert (
            demo_client.post(
                "/api/transfer/apply-anomalies",
                json={"payload": dummy, "edits": []},
            ).status_code
            == 403
        )
        assert demo_client.post("/api/transfer/import", json={"payload": dummy}).status_code == 403

    # 2. Owner Live Mode full round-trip
    with TestClient(api) as client:
        assert client.post("/api/auth/unlock", json={"passphrase": passphrase}).status_code == 200
        init_db(live_db, force=True)

        s1 = start_session("Pit 2", "The Point", start_time="2026-06-01T08:00:00Z", db_path=live_db)
        log_catch(
            s1,
            "Pit 2",
            "The Point",
            "Mirror",
            "Left",
            10500,
            caught_at="2026-06-01T12:00:00Z",
            db_path=live_db,
            bait="Cell Boilie",
            rig="Ronnie Rig",
        )
        end_session(s1, end_time="2026-06-01T18:00:00Z", db_path=live_db)

        # Invalid bundle returns 200 with is_valid=False and errors list on preview
        invalid_prev = client.post(
            "/api/transfer/preview",
            json={"payload": {"format_version": "9.9", "sessions": []}},
        )
        assert invalid_prev.status_code == 200
        assert invalid_prev.json()["is_valid"] is False
        assert len(invalid_prev.json()["errors"]) >= 1

        # Export bundle and inject an 'Unknown Swim' anomaly
        exported = client.get("/api/transfer/export").json()
        exported["sessions"][0]["swim_stints"][0]["swim_name"] = "Unknown Swim"

        prev = client.post(
            "/api/transfer/preview",
            json={"payload": exported, "mode": "append"},
        )
        assert prev.status_code == 200
        p_body = prev.json()
        assert p_body["is_valid"] is True
        assert p_body["needs_backup_prompt"] is True
        assert p_body["session_count"] == 1
        assert p_body["catch_count"] == 1
        assert len(p_body["anomalies"]) == 1
        anom = p_body["anomalies"][0]
        assert anom["entity_type"] == "stint"
        assert anom["field_name"] == "swim_name"
        assert anom["current_value"] == "Unknown Swim"
        assert len(p_body["flagged_matches"]) == 1
        flagged_ref = p_body["flagged_matches"][0]["catch_ref"]
        assert p_body["flagged_matches"][0]["reason"] == "existing_db"

        # Apply inline anomaly edit and verify anomaly clears in returned preview
        edited_res = client.post(
            "/api/transfer/apply-anomalies",
            json={
                "payload": exported,
                "mode": "append",
                "edits": [
                    {
                        "entity_type": anom["entity_type"],
                        "ref_id": anom["ref_id"],
                        "field_name": anom["field_name"],
                        "value": "The Point",
                    }
                ],
            },
        )
        assert edited_res.status_code == 200
        edited_body = edited_res.json()
        assert edited_body["preview"]["is_valid"] is True
        assert edited_body["preview"]["anomalies"] == []
        clean_payload = edited_body["payload"]
        assert clean_payload["sessions"][0]["swim_stints"][0]["swim_name"] == "The Point"

        # Server-side safety gates on /api/transfer/import
        no_backup = client.post(
            "/api/transfer/import",
            json={"payload": clean_payload, "mode": "append", "backup_acknowledged": False},
        )
        assert no_backup.status_code == 400

        no_confirm_replace = client.post(
            "/api/transfer/import",
            json={
                "payload": clean_payload,
                "mode": "replace",
                "backup_acknowledged": True,
                "confirm_replace": False,
            },
        )
        assert no_confirm_replace.status_code == 400

        bad_bundle_import = client.post(
            "/api/transfer/import",
            json={
                "payload": {"format_version": "9.9", "sessions": []},
                "mode": "append",
                "backup_acknowledged": True,
            },
        )
        assert bad_bundle_import.status_code == 400

        # Append mode skips flagged duplicate by default
        imp_skip = client.post(
            "/api/transfer/import",
            json={"payload": clean_payload, "mode": "append", "backup_acknowledged": True},
        )
        assert imp_skip.status_code == 200
        assert imp_skip.json()["catches_skipped"] == 1
        assert imp_skip.json()["catches_inserted"] == 0
        assert count_catches(db_path=live_db) == 1

        # Append mode with deflagged_catch_refs imports the duplicate + flushes NLQ cache
        nlq_module._TRANSLATION_CACHE[("import_sentinel", "q")] = (9999999999.0, object())  # type: ignore[assignment]
        imp_deflag = client.post(
            "/api/transfer/import",
            json={
                "payload": clean_payload,
                "mode": "append",
                "deflagged_catch_refs": [flagged_ref],
                "backup_acknowledged": True,
            },
        )
        assert imp_deflag.status_code == 200
        assert imp_deflag.json()["catches_inserted"] == 1
        assert imp_deflag.json()["deflagged_imported"] == 1
        assert count_catches(db_path=live_db) == 2
        assert len(nlq_module._TRANSLATION_CACHE) == 0

        # Replace All mode resets DB cleanly back to 1 catch
        imp_replace = client.post(
            "/api/transfer/import",
            json={
                "payload": clean_payload,
                "mode": "replace",
                "confirm_replace": True,
                "backup_acknowledged": True,
            },
        )
        assert imp_replace.status_code == 200
        assert imp_replace.json()["mode"] == "replace"
        assert imp_replace.json()["catches_inserted"] == 1
        assert count_catches(db_path=live_db) == 1

        # Empty Test DB automatically skips pre-import backup prompt
        assert client.post("/api/dev-tools/environment", json={"mode": "test"}).status_code == 200
        empty_prev = client.post(
            "/api/transfer/preview",
            json={"payload": clean_payload, "mode": "append"},
        )
        assert empty_prev.status_code == 200
        assert empty_prev.json()["needs_backup_prompt"] is False

        empty_imp = client.post(
            "/api/transfer/import",
            json={"payload": clean_payload, "mode": "append", "backup_acknowledged": False},
        )
        assert empty_imp.status_code == 200
        assert empty_imp.json()["environment_label"] == "Test"
        assert len(get_all_sessions(db_path=test_db)) == 1


def test_phase10_layer_boundaries_and_openapi_contract() -> None:
    """Ensure Phase 10 API modules have zero UI/Plotly imports and register all 11 OpenAPI routes."""
    phase10_files = [
        REPO_ROOT / "src" / "api" / "schemas" / "dev_tools.py",
        REPO_ROOT / "src" / "api" / "routers" / "offline.py",
        REPO_ROOT / "src" / "api" / "routers" / "dev_tools.py",
    ]
    for py_file in phase10_files:
        imports = _iter_imported_modules(py_file)
        forbidden = [
            mod
            for mod in imports
            if mod == "streamlit"
            or mod.startswith("streamlit.")
            or mod == "plotly"
            or mod.startswith("plotly.")
            or mod == "src.ui"
            or mod.startswith("src.ui.")
        ]
        assert forbidden == [], f"Forbidden UI/Plotly import(s) in {py_file}: {forbidden}"

    paths = default_app.openapi()["paths"]
    expected_routes = {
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
    missing = expected_routes - set(paths.keys())
    assert not missing, f"Missing Phase 10 OpenAPI routes: {sorted(missing)}"
