"""Headless FastAPI TestClient suite for Phase 6 (Auth, Demo Cookies, Bootstrap & Guards)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Depends
from fastapi.testclient import TestClient

from src.api.app import app as default_app
from src.api.app import create_app
from src.api.dependencies import (
    RequestContext,
    require_non_demo,
    require_sandbox_writable,
)
from src.api.session_store import (
    DEMO_SESSION_COOKIE_NAME,
    ENV_MODE_COOKIE_NAME,
    VisitorSessionStore,
    extract_client_ip,
    sign_demo_session_id,
)
from src.database.db import init_db, log_catch, start_session
from src.services.analytics_service import DEMO_NLQ_USED_COUNT_KEY
from src.utils import nlq, weather
from src.utils.auth import (
    OWNER_TOKEN_COOKIE_NAME,
    AuthConfig,
    create_owner_token,
    hash_passphrase,
)
from src.utils.media import MediaQuotaError
from src.utils.nlq import NLQQuerySpec, clear_nlq_cache
from src.utils.notifications import NotificationConfig
from src.utils.weather import clear_weather_cache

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


def _build_test_app(
    tmp_path: Path,
    *,
    public_demo_enabled: bool = True,
    pin_hash: str | None = None,
    store: VisitorSessionStore | None = None,
    now_box: list[datetime] | None = None,
    notify_titles: list[str] | None = None,
):
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    session_store = store if store is not None else VisitorSessionStore()

    notify_config = (
        NotificationConfig(ntfy_url="https://ntfy.sh/test-phase6")
        if notify_titles is not None
        else None
    )

    def _fake_opener(req: Any, timeout: float = 0.0) -> _FakeNotifyResponse:
        assert notify_titles is not None
        notify_titles.append(req.headers["Title"])
        return _FakeNotifyResponse()

    api = create_app(
        live_db_path=live_db,
        test_db_path=test_db,
        demo_dir=demo_dir,
        session_store=session_store,
        auth_config_loader=lambda: AuthConfig(
            public_demo_enabled=public_demo_enabled,
            pin_hash=pin_hash,
        ),
        notify_config=notify_config,
        notify_opener=_fake_opener if notify_titles is not None else None,
        now_provider=(lambda: now_box[0]) if now_box is not None else None,
        demo_session_count=1,
        demo_rng_seed=6,
    )
    return api, live_db, test_db, demo_dir, session_store


def test_health_endpoint_is_lightweight_and_sets_no_cookies(tmp_path: Path) -> None:
    """GET /api/health returns 200 ok without creating Demo sandboxes or setting cookies."""
    pin_hash = hash_passphrase("health-pass", iterations=1000)
    api, _, _, demo_dir, _ = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )

    with TestClient(api) as client:
        res = client.get("/api/health")

    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
    assert "set-cookie" not in res.headers
    assert not demo_dir.exists()


def test_local_dev_bootstrap_defaults_to_live_and_honors_test_cookie(tmp_path: Path) -> None:
    """When APP_PUBLIC_DEMO=false, bootstrap defaults to Live, returns tackle/active session, and honors test cookie."""
    api, live_db, test_db, demo_dir, _ = _build_test_app(
        tmp_path,
        public_demo_enabled=False,
        pin_hash=None,
    )
    init_db(live_db, force=True)
    live_sid = start_session("Pit 2", "The Point", start_time="2026-06-10T18:00", db_path=live_db)
    log_catch(
        live_sid,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        14200,
        caught_at="2026-06-11T04:15",
        bait="Mainline Cell 15mm",
        rig="Spinner Rig",
        db_path=live_db,
    )

    init_db(test_db, force=True)
    start_session("Test Lake", "Sandbar", start_time="2026-06-12T08:00", db_path=test_db)

    with TestClient(api) as client:
        live_res = client.get("/api/bootstrap")
        assert live_res.status_code == 200
        body = live_res.json()
        assert body["public_demo_enabled"] is False
        assert body["is_demo_mode"] is False
        assert body["is_test_mode"] is False
        assert body["environment_label"] == "Live"
        assert body["demo_nlq_remaining"] is None
        assert body["active_session"]["lake_name"] == "Pit 2"
        assert body["active_session"]["active_stint"]["swim_name"] == "The Point"
        assert body["tackle"] == {
            "lakes": ["Pit 2"],
            "swims_by_lake": {"Pit 2": ["The Point"]},
            "baits": ["Mainline Cell 15mm"],
            "rigs": ["Spinner Rig"],
        }
        assert DEMO_SESSION_COOKIE_NAME not in live_res.cookies
        assert not demo_dir.exists()

        # Unknown env_mode values strictly default back to Live
        client.cookies.set(ENV_MODE_COOKIE_NAME, "staging")
        invalid_mode_res = client.get("/api/bootstrap")
        assert invalid_mode_res.status_code == 200
        assert invalid_mode_res.json()["is_test_mode"] is False

        # Valid fishing_env_mode=test switches cleanly to Test DB
        client.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        test_res = client.get("/api/bootstrap")
        assert test_res.status_code == 200
        test_body = test_res.json()
        assert test_body["is_test_mode"] is True
        assert test_body["environment_label"] == "Test"
        assert test_body["active_session"]["lake_name"] == "Test Lake"


def test_public_demo_bootstrap_isolates_visitors_and_masks_status(tmp_path: Path) -> None:
    """Two anonymous Demo visitors get separate seeded SQLite sandboxes, HttpOnly cookies, and masked status."""
    pin_hash = hash_passphrase("demo-secret", iterations=1000)
    api, _, _, demo_dir, store = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )

    with TestClient(api) as visitor_a, TestClient(api) as visitor_b:
        # Even if visitor A sends fishing_env_mode=test, Demo Mode ignores it
        visitor_a.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        res_a1 = visitor_a.get("/api/bootstrap")
        assert res_a1.status_code == 200
        body_a1 = res_a1.json()
        assert body_a1["public_demo_enabled"] is True
        assert body_a1["is_demo_mode"] is True
        assert body_a1["is_test_mode"] is False
        assert body_a1["owner_unlock_configured"] is True
        assert body_a1["environment_label"] == "Demo"
        assert body_a1["demo_nlq_remaining"] == 3
        assert body_a1["status"]["storage"] == "Isolated Demo Sandbox (Ephemeral SQLite)"
        assert len(body_a1["tackle"]["lakes"]) >= 1
        assert body_a1["tackle"]["swims_by_lake"]

        set_cookie_a = res_a1.headers.get("set-cookie", "")
        assert f"{DEMO_SESSION_COOKIE_NAME}=" in set_cookie_a
        assert "httponly" in set_cookie_a.lower()
        assert "samesite=lax" in set_cookie_a.lower()

        demo_files_after_a1 = list(demo_dir.glob("demo_*.db"))
        assert len(demo_files_after_a1) == 1
        sid_a = demo_files_after_a1[0].stem.removeprefix("demo_")

        # Mutate Visitor A's NLQ quota in the store and confirm repeat request reuses same sandbox/state
        state_a = store.get_demo_state(sid_a)
        assert state_a is not None
        state_a[DEMO_NLQ_USED_COUNT_KEY] = 2

        res_a2 = visitor_a.get("/api/bootstrap")
        assert res_a2.status_code == 200
        assert res_a2.json()["demo_nlq_remaining"] == 1
        assert len(list(demo_dir.glob("demo_*.db"))) == 1

        # Visitor B gets a completely separate Demo DB and fresh quota
        res_b = visitor_b.get("/api/bootstrap")
        assert res_b.status_code == 200
        assert res_b.json()["demo_nlq_remaining"] == 3
        demo_files_after_b = sorted(demo_dir.glob("demo_*.db"))
        assert len(demo_files_after_b) == 2
        assert (
            visitor_a.cookies.get(DEMO_SESSION_COOKIE_NAME)
            != visitor_b.cookies.get(DEMO_SESSION_COOKIE_NAME)
        )


def test_demo_cookie_tampering_eviction_recovery_and_failsafe_mode(tmp_path: Path) -> None:
    """Tampered cookies, evicted sandboxes, and unconfigured pin_hash fail safe cleanly into Demo Mode."""
    api, _, _, demo_dir, store = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=None,  # Fail-safe Demo Mode with automatic startup signing fallback
    )

    with TestClient(api) as client:
        # 1. Tampered Demo cookie is ignored and replaced with a valid signed cookie
        res1 = client.get(
            "/api/bootstrap",
            headers={"Cookie": f"{DEMO_SESSION_COOKIE_NAME}=d1.../../etc/passwd.deadbeef"},
        )
        assert res1.status_code == 200
        body1 = res1.json()
        assert body1["is_demo_mode"] is True
        assert body1["owner_unlock_configured"] is False
        assert body1["demo_nlq_remaining"] == 3

        first_cookie = res1.cookies.get(DEMO_SESSION_COOKIE_NAME)
        assert first_cookie is not None and first_cookie.startswith("d1.")
        demo_files = list(demo_dir.glob("demo_*.db"))
        assert len(demo_files) == 1
        first_file = demo_files[0]
        first_sid = first_file.stem.removeprefix("demo_")

        # 2. Second request with fallback-signed cookie keeps the exact same sandbox
        state = store.get_demo_state(first_sid)
        assert state is not None
        state[DEMO_NLQ_USED_COUNT_KEY] = 1
        res2 = client.get("/api/bootstrap")
        assert res2.status_code == 200
        assert res2.json()["demo_nlq_remaining"] == 2

        # 3. Simulate disk eviction -> next request rotates to a fresh sandbox and resets state
        first_file.unlink()
        res3 = client.get("/api/bootstrap")
        assert res3.status_code == 200
        assert res3.json()["demo_nlq_remaining"] == 3
        assert client.cookies.get(DEMO_SESSION_COOKIE_NAME) != first_cookie

        # 4. Unconfigured LIVE_ACCESS_PIN_HASH returns 503 on unlock
        unlock_res = client.post("/api/auth/unlock", json={"passphrase": "any-pass"})
        assert unlock_res.status_code == 503
        assert unlock_res.json()["success"] is False
        assert unlock_res.json()["is_demo_mode"] is True


def test_owner_cookie_unlocks_live_and_rejects_expired_tampered_or_rotated_tokens(
    tmp_path: Path,
) -> None:
    """Valid owner cookie unlocks Live Mode directly; expired, tampered, or rotated tokens stay in Demo."""
    now_box = [datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)]
    pin_hash = hash_passphrase("owner-pass-v1", iterations=1000)
    old_hash = hash_passphrase("owner-pass-old", iterations=1000)

    api, live_db, _, demo_dir, _ = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
        now_box=now_box,
    )
    init_db(live_db, force=True)
    start_session("Owner Live Pit", "Point", start_time="2026-12-22T06:00", db_path=live_db)

    valid_token = create_owner_token(pin_hash, ttl_seconds=3600, now=now_box[0])
    expired_token = create_owner_token(
        pin_hash,
        ttl_seconds=60,
        now=now_box[0] - timedelta(minutes=5),
    )
    rotated_token = create_owner_token(old_hash, ttl_seconds=3600, now=now_box[0])

    # 1. Valid owner cookie unlocks Live immediately without creating any Demo DB
    with TestClient(api) as client:
        client.cookies.set(OWNER_TOKEN_COOKIE_NAME, valid_token)
        res = client.get("/api/bootstrap")
        assert res.status_code == 200
        body = res.json()
        assert body["is_demo_mode"] is False
        assert body["is_test_mode"] is False
        assert body["active_session"]["lake_name"] == "Owner Live Pit"
        assert not demo_dir.exists()

        # Owner can also opt into Test mode via fishing_env_mode cookie
        client.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        test_res = client.get("/api/bootstrap")
        assert test_res.status_code == 200
        assert test_res.json()["is_test_mode"] is True

    # 2. Expired, tampered, and rotated tokens all fail safe into Demo Mode
    for bad_token in (expired_token, f"{valid_token}tamper", rotated_token):
        with TestClient(api) as bad_client:
            bad_client.cookies.set(OWNER_TOKEN_COOKIE_NAME, bad_token)
            bad_res = bad_client.get("/api/bootstrap")
            assert bad_res.status_code == 200
            assert bad_res.json()["is_demo_mode"] is True


def test_https_forwarded_proto_controls_secure_cookie_flag(tmp_path: Path) -> None:
    """Cookies omit Secure on plain HTTP and include Secure when X-Forwarded-Proto: https is set."""
    pin_hash = hash_passphrase("https-secret", iterations=1000)
    api, _, _, _, _ = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )

    with TestClient(api) as http_client:
        http_res = http_client.get("/api/bootstrap")
        http_cookie = http_res.headers.get("set-cookie", "").lower()
        assert "httponly" in http_cookie
        assert "; secure" not in http_cookie

    with TestClient(api) as https_client:
        https_demo_res = https_client.get(
            "/api/bootstrap",
            headers={"X-Forwarded-Proto": "https"},
        )
        https_demo_cookie = https_demo_res.headers.get("set-cookie", "").lower()
        assert "httponly" in https_demo_cookie
        assert "secure" in https_demo_cookie

        https_unlock_res = https_client.post(
            "/api/auth/unlock",
            json={"passphrase": "https-secret"},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert https_unlock_res.status_code == 200
        set_cookies = https_unlock_res.headers.get_list("set-cookie")
        owner_header = next(h for h in set_cookies if h.startswith(f"{OWNER_TOKEN_COOKIE_NAME}="))
        assert "httponly" in owner_header.lower()
        assert "samesite=lax" in owner_header.lower()
        assert "secure" in owner_header.lower()


def test_owner_unlock_ip_lockout_ntfy_alerts_and_demo_cleanup(tmp_path: Path) -> None:
    """IP lockout resists cookie clearing & spoofed XFF prefixes, fires single ntfy alert, and cleans Demo DB on unlock."""
    now_box = [datetime(2026, 12, 22, 15, 0, 0, tzinfo=UTC)]
    pin_hash = hash_passphrase("correct-carp-pass", iterations=1000)
    notify_titles: list[str] = []

    api, _, _, demo_dir, store = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
        now_box=now_box,
        notify_titles=notify_titles,
    )

    with TestClient(api) as client:
        # 1. Boot into Demo Mode so a Demo SQLite file exists on disk
        boot = client.get("/api/bootstrap", headers={"X-Forwarded-For": "198.51.100.10"})
        assert boot.status_code == 200
        demo_cookie_val = client.cookies.get(DEMO_SESSION_COOKIE_NAME)
        assert demo_cookie_val is not None
        demo_files = list(demo_dir.glob("demo_*.db"))
        assert len(demo_files) == 1
        demo_file = demo_files[0]
        demo_sid = demo_file.stem.removeprefix("demo_")

        # Empty passphrase returns 422 without burning a lockout attempt
        blank = client.post(
            "/api/auth/unlock",
            json={"passphrase": ""},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert blank.status_code == 422

        # 2. Failed attempt #1 -> 401
        r1 = client.post(
            "/api/auth/unlock",
            json={"passphrase": "wrong-1"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert r1.status_code == 401
        assert r1.json()["lockout"]["failed_attempts"] == 1
        assert notify_titles == []

        # 3. Clear ALL cookies and prepend a spoofed IP -> right-most IP still matches 198.51.100.10!
        client.cookies.clear()
        r2 = client.post(
            "/api/auth/unlock",
            json={"passphrase": "wrong-2"},
            headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.10"},
        )
        assert r2.status_code == 401
        assert r2.json()["lockout"]["failed_attempts"] == 2
        assert notify_titles == []

        # 4. Failed attempt #3 -> 429 + Retry-After + single ntfy lockout alert
        r3 = client.post(
            "/api/auth/unlock",
            json={"passphrase": "wrong-3"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert r3.status_code == 429
        assert int(r3.headers["retry-after"]) == 60
        assert r3.json()["lockout"]["is_locked"] is True
        assert notify_titles == ["Dad Fishing PWA: Owner Lockout Triggered"]

        # 5. Attempt #4 during lockout -> still 429 and NO duplicate ntfy alert
        r4 = client.post(
            "/api/auth/unlock",
            json={"passphrase": "correct-carp-pass"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert r4.status_code == 429
        assert notify_titles == ["Dad Fishing PWA: Owner Lockout Triggered"]

        # 6. A different real client IP is NOT locked out
        other_ip = client.post(
            "/api/auth/unlock",
            json={"passphrase": "wrong-other"},
            headers={"X-Forwarded-For": "203.0.113.99"},
        )
        assert other_ip.status_code == 401
        assert other_ip.json()["lockout"]["failed_attempts"] == 1

        # 7. Advance clock past 60s lockout and submit valid passphrase with original Demo cookie
        now_box[0] = now_box[0] + timedelta(seconds=61)
        client.cookies.set(DEMO_SESSION_COOKIE_NAME, demo_cookie_val, domain="testserver.local")
        client.cookies.set(ENV_MODE_COOKIE_NAME, "test", domain="testserver.local")

        ok = client.post(
            "/api/auth/unlock",
            json={"passphrase": "correct-carp-pass"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert ok.status_code == 200
        set_cookie_headers = ok.headers.get_list("set-cookie")
        assert any(
            h.startswith(f"{DEMO_SESSION_COOKIE_NAME}=") and "max-age=0" in h.lower()
            for h in set_cookie_headers
        )
        assert any(
            h.startswith(f"{ENV_MODE_COOKIE_NAME}=") and "max-age=0" in h.lower()
            for h in set_cookie_headers
        )
        ok_body = ok.json()
        assert ok_body["success"] is True
        assert ok_body["is_demo_mode"] is False
        assert ok_body["is_test_mode"] is False
        assert not demo_file.exists()
        assert store.get_demo_state(demo_sid) is None
        assert notify_titles == [
            "Dad Fishing PWA: Owner Lockout Triggered",
            "Dad Fishing PWA: Owner Login",
        ]

        # Subsequent bootstrap lands in Live Mode (env_mode cookie was cleared)
        live_boot = client.get("/api/bootstrap", headers={"X-Forwarded-For": "198.51.100.10"})
        assert live_boot.status_code == 200
        assert live_boot.json()["is_demo_mode"] is False
        assert live_boot.json()["is_test_mode"] is False


def test_owner_lock_clears_cookies_flushes_caches_and_returns_to_demo(tmp_path: Path) -> None:
    """POST /api/auth/lock clears owner/env cookies, flushes caches, and returns visitor to Demo Mode."""
    clear_nlq_cache()
    clear_weather_cache()

    pin_hash = hash_passphrase("lock-test-pass", iterations=1000)
    api, _, _, _, _ = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )

    with TestClient(api) as client:
        unlock = client.post("/api/auth/unlock", json={"passphrase": "lock-test-pass"})
        assert unlock.status_code == 200
        client.cookies.set(ENV_MODE_COOKIE_NAME, "test")

        # Seed process caches to confirm lock flushes them
        nlq._SCOPE_TRANSLATION_CACHE[("env:live", "q", "2026-12-22")] = (
            1.0,
            NLQQuerySpec(is_supported=True, aggregation_intent="summary"),
        )
        weather._CATCH_WEATHER_CACHE[(52.04, -0.76, "2026-06-15T12:00")] = (1.0, None)

        lock_res = client.post("/api/auth/lock")
        assert lock_res.status_code == 200
        assert lock_res.json()["success"] is True
        assert lock_res.json()["is_demo_mode"] is True
        assert lock_res.json()["is_test_mode"] is False
        assert nlq._SCOPE_TRANSLATION_CACHE == {}
        assert weather._CATCH_WEATHER_CACHE == {}

        # Next bootstrap lands back in Demo Mode
        boot = client.get("/api/bootstrap")
        assert boot.status_code == 200
        assert boot.json()["is_demo_mode"] is True
        assert boot.json()["is_test_mode"] is False

    # Idempotent 200 OK when Public Demo Mode is disabled (local dev)
    local_api, _, _, _, _ = _build_test_app(tmp_path / "local", public_demo_enabled=False)
    with TestClient(local_api) as local_client:
        local_lock = local_client.post("/api/auth/lock")
        assert local_lock.status_code == 200
        assert local_lock.json()["public_demo_enabled"] is False
        assert local_lock.json()["is_demo_mode"] is False


def test_guard_dependencies_and_global_exception_handlers(tmp_path: Path) -> None:
    """Verify require_non_demo, require_sandbox_writable, and 400/403/404/429 exception handlers."""
    pin_hash = hash_passphrase("guard-pass", iterations=1000)
    api, _, _, _, _ = _build_test_app(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )

    @api.get("/_test/non-demo")
    def _non_demo(ctx: RequestContext = Depends(require_non_demo)) -> dict[str, bool]:
        return {"is_demo_mode": ctx.is_demo_mode}

    @api.get("/_test/sandbox-only")
    def _sandbox_only(ctx: RequestContext = Depends(require_sandbox_writable)) -> dict[str, bool]:
        return {"is_demo_mode": ctx.is_demo_mode, "is_test_mode": ctx.is_test_mode}

    @api.get("/_test/raise/{kind}")
    def _raise_err(kind: str) -> dict[str, str]:
        if kind == "quota":
            raise MediaQuotaError("Demo photo limit reached.")
        if kind == "value":
            raise ValueError("Invalid catch weight.")
        if kind == "perm":
            raise PermissionError("Forbidden action.")
        if kind == "lookup":
            raise LookupError("Catch 999 not found.")
        return {"ok": "true"}

    with TestClient(api) as client:
        # Demo Mode: non-demo blocked (403), sandbox-only allowed (200)
        assert client.get("/_test/non-demo").status_code == 403
        assert client.get("/_test/sandbox-only").status_code == 200

        # Unlock into Live Mode: non-demo allowed (200), sandbox-only blocked (403)
        assert client.post("/api/auth/unlock", json={"passphrase": "guard-pass"}).status_code == 200
        assert client.get("/_test/non-demo").status_code == 200
        assert client.get("/_test/sandbox-only").status_code == 403

        # Switch to Test Mode: both allowed (200)
        client.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        assert client.get("/_test/non-demo").status_code == 200
        assert client.get("/_test/sandbox-only").status_code == 200

        # Global exception handlers (MediaQuotaError -> 429, not 400!)
        assert client.get("/_test/raise/quota").status_code == 429
        assert client.get("/_test/raise/value").status_code == 400
        assert client.get("/_test/raise/perm").status_code == 403
        assert client.get("/_test/raise/lookup").status_code == 404


def test_api_package_layer_boundaries_session_store_and_openapi() -> None:
    """Assert zero streamlit/src.ui imports in src/api/, helper unit invariants, and OpenAPI routes."""
    api_files = sorted((REPO_ROOT / "src" / "api").rglob("*.py"))
    assert len(api_files) >= 4

    for py_file in api_files:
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

    # Verify helper unit contracts
    assert extract_client_ip({"X-Forwarded-For": "10.0.0.1, 203.0.113.5"}, "127.0.0.1") == "203.0.113.5"
    assert extract_client_ip({}, "127.0.0.1") == "127.0.0.1"
    assert extract_client_ip({}, None) == "unknown"

    pin_hash = hash_passphrase("domain-sep-test", iterations=1000)
    demo_token = sign_demo_session_id("abcd1234ef567890", pin_hash)
    assert demo_token.startswith("d1.abcd1234ef567890.")

    # Default module-level app exposes Phase 6 OpenAPI contract
    schema = default_app.openapi()
    paths = set(schema["paths"].keys())
    assert {"/api/health", "/api/bootstrap", "/api/auth/unlock", "/api/auth/lock"}.issubset(paths)
