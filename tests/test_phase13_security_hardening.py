"""Headless security hardening test suite for Stage 2, Phase 13 (zero live network calls)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.api.app import DISABLE_API_DOCS_ENV, create_app
from src.api.session_store import DEMO_SESSION_COOKIE_NAME, VisitorSessionStore
from src.database.db import init_db, start_session
from src.utils import auth as auth_utils
from src.utils.auth import (
    LIVE_ACCESS_PIN_HASH_ENV,
    OWNER_TOKEN_COOKIE_NAME,
    PUBLIC_DEMO_ENV,
    REQUIRE_OWNER_AUTH_ENV,
    AuthConfig,
    attempt_owner_unlock,
    hash_passphrase,
    load_auth_config,
)
from src.utils.nlq import GeminiConfig, clear_nlq_cache
from src.utils.notifications import NotificationConfig


class _FakeNotifyResponse:
    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __enter__(self) -> _FakeNotifyResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _build_hardened_app(
    tmp_path: Path,
    *,
    public_demo_enabled: bool = False,
    require_owner_auth: bool = False,
    pin_hash: str | None = None,
    store: VisitorSessionStore | None = None,
    now_box: list[datetime] | None = None,
    notify_titles: list[str] | None = None,
    nlq_config: GeminiConfig | None = None,
    nlq_llm_caller: Any = None,
    frontend_dist_dir: Path | None = None,
    enable_docs: bool | None = None,
):
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    session_store = store if store is not None else VisitorSessionStore()

    notify_config = (
        NotificationConfig(ntfy_url="https://ntfy.sh/test-phase13")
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
            require_owner_auth=require_owner_auth,
        ),
        notify_config=notify_config,
        notify_opener=_fake_opener if notify_titles is not None else None,
        nlq_config_loader=lambda: nlq_config,
        nlq_llm_caller=nlq_llm_caller,
        now_provider=(lambda: now_box[0]) if now_box is not None else None,
        demo_session_count=1,
        demo_rng_seed=13,
        frontend_dist_dir=frontend_dist_dir,
        enable_docs=enable_docs,
    )
    return api, live_db, test_db, demo_dir, session_store


def test_load_auth_config_parses_require_owner_auth_and_suppresses_dotenv_under_pytest(
    tmp_path: Path,
) -> None:
    """Verify APP_REQUIRE_OWNER_AUTH parsing, env precedence, and PYTEST_CURRENT_TEST suppression."""
    env_file = tmp_path / ".env"
    stored_hash = hash_passphrase("private-lock-pass", iterations=1000)
    env_file.write_text(
        (
            f"{PUBLIC_DEMO_ENV}=false\n"
            f"{REQUIRE_OWNER_AUTH_ENV}=true\n"
            f"{LIVE_ACCESS_PIN_HASH_ENV}={stored_hash}\n"
        ),
        encoding="utf-8",
    )

    cfg = load_auth_config(environ={}, env_file=env_file, allow_dotenv=True)
    assert cfg.public_demo_enabled is False
    assert cfg.require_owner_auth is True
    assert cfg.owner_unlock_configured is True

    # os.environ overrides .env
    overridden = load_auth_config(
        environ={REQUIRE_OWNER_AUTH_ENV: "false"},
        env_file=env_file,
        allow_dotenv=True,
    )
    assert overridden.require_owner_auth is False

    # PYTEST_CURRENT_TEST suppresses .env automatically
    suppressed = load_auth_config(
        environ={"PYTEST_CURRENT_TEST": "tests/test_phase13_security_hardening.py::test"},
        env_file=env_file,
    )
    assert suppressed.require_owner_auth is False
    assert suppressed.public_demo_enabled is False
    assert suppressed.pin_hash is None


def test_private_lock_mode_fail_closed_401_zero_leak_bootstrap_and_unlock_lock_lifecycle(
    tmp_path: Path,
) -> None:
    """Verify fail-closed Private Lock (Lock wins over Demo & missing hash), 401s, zero-leak bootstrap, and lifecycle."""
    pin = "private-live-carp-passphrase"
    pin_hash = hash_passphrase(pin, iterations=1000)

    # 1. Both APP_REQUIRE_OWNER_AUTH=true and APP_PUBLIC_DEMO=true -> Lock wins (fail-closed)
    api, live_db, test_db, demo_dir, _ = _build_hardened_app(
        tmp_path / "both_flags",
        public_demo_enabled=True,
        require_owner_auth=True,
        pin_hash=pin_hash,
    )

    with TestClient(api) as client:
        # Health stays open for Cloud Run probes
        assert client.get("/api/health").status_code == 200

        # Stripped-down 200 Locked bootstrap with zero DB/tackle/cloud leaks
        boot_locked = client.get("/api/bootstrap")
        assert boot_locked.status_code == 200
        b_body = boot_locked.json()
        assert b_body["require_owner_auth"] is True
        assert b_body["is_locked"] is True
        assert b_body["public_demo_enabled"] is False
        assert b_body["is_demo_mode"] is False
        assert b_body["is_test_mode"] is False
        assert b_body["owner_unlock_configured"] is True
        assert b_body["environment_label"] == "Locked"
        assert b_body["status"] == {"storage": "Locked", "media": "Locked", "nlq": "Locked"}
        assert b_body["active_session"] is None
        assert b_body["tackle"] == {"lakes": [], "swims_by_lake": {}, "baits": [], "rigs": []}
        assert b_body["demo_nlq_remaining"] is None

        # Every data route returns 401 without touching disk or initializing any DB
        for endpoint in (
            "/api/sessions",
            "/api/sessions/active",
            "/api/catches",
            "/api/tackle/options",
            "/api/conditions/lakes",
            "/api/analytics/snapshot",
            "/api/nlq/presets",
            "/api/offline/context",
            "/api/dev-tools/status",
            "/api/transfer/export",
        ):
            res = client.get(endpoint)
            assert res.status_code == 401, f"Expected 401 on locked {endpoint}, got {res.status_code}"
            assert res.json()["detail"] == "Owner authentication required."

        assert not live_db.exists()
        assert not test_db.exists()
        assert not demo_dir.exists()

        # Pre-seed Live DB directly, then unlock via Owner passphrase
        init_db(live_db, force=True)
        start_session("Secret Private Pit", "Point", start_time="2026-06-10T18:00", db_path=live_db)

        unlock = client.post("/api/auth/unlock", json={"passphrase": pin})
        assert unlock.status_code == 200
        assert unlock.json()["success"] is True
        assert unlock.json()["is_demo_mode"] is False
        assert OWNER_TOKEN_COOKIE_NAME in client.cookies

        # Unlocked bootstrap hydrates Live data cleanly
        boot_live = client.get("/api/bootstrap")
        assert boot_live.status_code == 200
        bl_body = boot_live.json()
        assert bl_body["require_owner_auth"] is True
        assert bl_body["is_locked"] is False
        assert bl_body["is_demo_mode"] is False
        assert bl_body["environment_label"] == "Live"
        assert bl_body["active_session"]["lake_name"] == "Secret Private Pit"
        assert client.get("/api/sessions").status_code == 200

        # Explicit re-lock clears owner cookie and returns to locked state (not Demo)
        relock = client.post("/api/auth/lock")
        assert relock.status_code == 200
        rl_body = relock.json()
        assert rl_body["success"] is True
        assert rl_body["require_owner_auth"] is True
        assert rl_body["is_locked"] is True
        assert rl_body["is_demo_mode"] is False

        assert client.get("/api/sessions").status_code == 401
        assert client.get("/api/bootstrap").json()["is_locked"] is True
        assert not demo_dir.exists()

    # 2. Missing LIVE_ACCESS_PIN_HASH with APP_REQUIRE_OWNER_AUTH=true -> fails closed (never opens Live)
    missing_hash_api, mh_live_db, _, _, _ = _build_hardened_app(
        tmp_path / "missing_hash",
        public_demo_enabled=False,
        require_owner_auth=True,
        pin_hash=None,
    )
    with TestClient(missing_hash_api) as client:
        boot = client.get("/api/bootstrap")
        assert boot.status_code == 200
        assert boot.json()["is_locked"] is True
        assert boot.json()["owner_unlock_configured"] is False
        assert client.get("/api/sessions").status_code == 401
        assert client.post("/api/auth/unlock", json={"passphrase": "guess"}).status_code == 503
        assert not mh_live_db.exists()


def test_exponential_lockout_backoff_quiet_reset_and_global_unlock_throttle(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Verify 60s->300s->1800s->7200s per-IP ladder, 2h quiet reset, and global 15/15m throttle + single ntfy."""
    stored_hash = hash_passphrase("ladder-secret", iterations=1000)
    state: dict[str, Any] = {}
    t = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)

    # 1. Pure exponential ladder verification: 60 -> 300 -> 1800 -> 7200 -> 7200 (cap)
    for expected_lock in (60, 300, 1800, 7200, 7200):
        for attempt_idx in range(3):
            res = attempt_owner_unlock("wrong", stored_hash, state, now=t)
            assert res.success is False
            if attempt_idx < 2:
                assert res.lockout.is_locked is False
            else:
                assert res.lockout.is_locked is True
                assert res.lockout.remaining_seconds == expected_lock
            t += timedelta(seconds=1)
        # Advance just past the lockout duration (still inside 2h quiet window)
        t += timedelta(seconds=expected_lock + 1)

    # 2. Advance past the 2-hour quiet period after the previous lockout ended -> cools back down to 60s
    t += timedelta(seconds=7205)
    for attempt_idx in range(3):
        res = attempt_owner_unlock("wrong", stored_hash, state, now=t)
        if attempt_idx == 2:
            assert res.lockout.is_locked is True
            assert res.lockout.remaining_seconds == 60
        t += timedelta(seconds=1)

    # 3. Successful unlock after cooldown resets escalation immediately back to 60s
    t += timedelta(seconds=65)
    ok = attempt_owner_unlock("ladder-secret", stored_hash, state, now=t)
    assert ok.success is True
    for attempt_idx in range(3):
        res = attempt_owner_unlock("wrong", stored_hash, state, now=t)
        if attempt_idx == 2:
            assert res.lockout.remaining_seconds == 60
        t += timedelta(seconds=1)

    # 4. HTTP Global Unlock Throttle across rotating IPs (15 failures / 15 min) + single ntfy alert
    now_box = [datetime(2026, 12, 25, 14, 0, 0, tzinfo=UTC)]
    notify_titles: list[str] = []
    api, _, _, _, _ = _build_hardened_app(
        tmp_path,
        require_owner_auth=True,
        pin_hash=stored_hash,
        now_box=now_box,
        notify_titles=notify_titles,
    )

    with TestClient(api) as client:
        # 14 failures across 7 distinct IPs (2 failures each -> none individually IP-locked)
        for idx in range(14):
            ip = f"198.51.100.{idx // 2 + 1}"
            res = client.post(
                "/api/auth/unlock",
                json={"passphrase": "wrong"},
                headers={"X-Forwarded-For": ip},
            )
            assert res.status_code == 401
        assert notify_titles == []

        # Spam an already-locked IP first? Verify an already-locked IP does not count twice:
        # Trigger IP #1's 3rd failure (15th global failure -> trips BOTH IP lockout and global throttle!)
        r15 = client.post(
            "/api/auth/unlock",
            json={"passphrase": "wrong"},
            headers={"X-Forwarded-For": "198.51.100.1"},
        )
        assert r15.status_code == 429
        assert int(r15.headers["retry-after"]) >= 60
        assert "Dad Fishing PWA: Global Unlock Throttle Triggered" in notify_titles
        global_alerts_before = notify_titles.count(
            "Dad Fishing PWA: Global Unlock Throttle Triggered"
        )
        assert global_alerts_before == 1

        # 16th request from brand-new IP (even with VALID passphrase!) -> 429 BEFORE PBKDF2, zero duplicate alert
        def _forbid_pbkdf2(*_args: object, **_kwargs: object) -> bool:
            raise AssertionError("PBKDF2 must not run while container-wide global throttle is active!")

        monkeypatch.setattr(auth_utils, "verify_passphrase", _forbid_pbkdf2)
        r16 = client.post(
            "/api/auth/unlock",
            json={"passphrase": "ladder-secret"},
            headers={"X-Forwarded-For": "203.0.113.250"},
        )
        assert r16.status_code == 429
        assert int(r16.headers["retry-after"]) >= 1
        assert (
            notify_titles.count("Dad Fishing PWA: Global Unlock Throttle Triggered") == 1
        )


def test_cookie_drop_demo_nlq_ip_and_global_limits_and_sandbox_provisioning_cap(
    tmp_path: Path,
) -> None:
    """Verify IP/global Demo NLQ caps (presets & cache exempt) and IP Demo sandbox creation cap."""
    clear_nlq_cache()
    now_box = [datetime(2026, 6, 15, 12, 0, 0, tzinfo=UTC)]
    pin_hash = hash_passphrase("demo-guard-pass", iterations=1000)

    llm_calls = [0]

    def _fake_llm(_cfg: Any, _sys: str, _prompt: str, _timeout: float) -> dict[str, Any]:
        llm_calls[0] += 1
        return {
            "is_supported": True,
            "aggregation_intent": "summary",
            "sort_metric": "count",
            "recommended_chart": "weight_distribution",
        }

    # 1. Cookie-drop Demo NLQ per-IP cap (6/IP/hr) with cached repeats + presets exempt
    nlq_store = VisitorSessionStore(
        demo_nlq_ip_limit=6,
        demo_nlq_global_limit=50,
        demo_provision_ip_limit=20,  # isolate NLQ limit test from sandbox cap
    )
    api, _, _, _, _ = _build_hardened_app(
        tmp_path / "nlq_ip",
        public_demo_enabled=True,
        pin_hash=pin_hash,
        store=nlq_store,
        now_box=now_box,
        nlq_config=GeminiConfig(api_key="fake-key"),
        nlq_llm_caller=_fake_llm,
    )

    ip_headers = {"X-Forwarded-For": "198.51.100.77"}
    with TestClient(api) as client:
        # Session 1: 3 distinct live questions
        for idx in range(1, 4):
            r = client.post(
                "/api/nlq/ask",
                json={"question": f"Session 1 query {idx}"},
                headers=ip_headers,
            )
            assert r.status_code == 200
            assert r.json()["from_cache"] is False

        # Drop Demo cookie -> Session 2: 3 more distinct live questions (total 6 for this IP)
        client.cookies.clear()
        for idx in range(1, 4):
            r = client.post(
                "/api/nlq/ask",
                json={"question": f"Session 2 query {idx}"},
                headers=ip_headers,
            )
            assert r.status_code == 200
            assert r.json()["from_cache"] is False
        assert llm_calls[0] == 6

        # Drop cookie again -> Session 3: 7th live uncached question blocked with 429 + Retry-After!
        client.cookies.clear()
        blocked = client.post(
            "/api/nlq/ask",
            json={"question": "Seventh live question after cookie drop"},
            headers=ip_headers,
        )
        assert blocked.status_code == 429
        assert blocked.json()["error_code"] == "rate_limited"
        assert int(blocked.headers["retry-after"]) >= 1
        assert DEMO_SESSION_COOKIE_NAME in blocked.headers.get("set-cookie", "")
        assert llm_calls[0] == 6  # Gemini was NOT called

        # All 5 instant presets remain 200 OK even after hitting the IP AI cap
        preset_res = client.post("/api/nlq/presets/top_swims", headers=ip_headers)
        assert preset_res.status_code == 200

    # Verify cached repeat bypasses IP cap cleanly on the same Demo session
    clear_nlq_cache()
    llm_calls[0] = 0
    cache_store = VisitorSessionStore(demo_nlq_ip_limit=1, demo_nlq_global_limit=50)
    cache_api, _, _, _, _ = _build_hardened_app(
        tmp_path / "nlq_cache",
        public_demo_enabled=True,
        pin_hash=pin_hash,
        store=cache_store,
        now_box=now_box,
        nlq_config=GeminiConfig(api_key="fake-key"),
        nlq_llm_caller=_fake_llm,
    )
    with TestClient(cache_api) as client:
        first = client.post("/api/nlq/ask", json={"question": "Biggest mirrors"}, headers=ip_headers)
        assert first.status_code == 200
        assert llm_calls[0] == 1

        # Cached repeat succeeds with 0 extra LLM calls even though IP limit=1 is full
        repeat = client.post(
            "/api/nlq/ask",
            json={"question": "  biggest MIRRORS "},
            headers=ip_headers,
        )
        assert repeat.status_code == 200
        assert repeat.json()["from_cache"] is True
        assert llm_calls[0] == 1

        # A brand-new uncached question hits 429
        second = client.post("/api/nlq/ask", json={"question": "Top swims"}, headers=ip_headers)
        assert second.status_code == 429
        assert second.json()["error_code"] == "rate_limited"

    # 2. Container-wide Demo NLQ cap blocks rotating IPs, while unlocked Owner stays uncapped
    clear_nlq_cache()
    llm_calls[0] = 0
    global_store = VisitorSessionStore(demo_nlq_ip_limit=6, demo_nlq_global_limit=2)
    global_api, _, _, _, _ = _build_hardened_app(
        tmp_path / "nlq_global",
        public_demo_enabled=True,
        pin_hash=pin_hash,
        store=global_store,
        now_box=now_box,
        nlq_config=GeminiConfig(api_key="fake-key"),
        nlq_llm_caller=_fake_llm,
    )
    with TestClient(global_api) as client:
        for idx, ip in enumerate(("198.51.100.1", "198.51.100.2"), start=1):
            client.cookies.clear()
            r = client.post(
                "/api/nlq/ask",
                json={"question": f"Global q {idx}"},
                headers={"X-Forwarded-For": ip},
            )
            assert r.status_code == 200

        client.cookies.clear()
        g_blocked = client.post(
            "/api/nlq/ask",
            json={"question": "Global q 3"},
            headers={"X-Forwarded-For": "198.51.100.3"},
        )
        assert g_blocked.status_code == 429
        assert g_blocked.json()["error_code"] == "rate_limited"
        assert llm_calls[0] == 2

        # Unlocking Owner into Live Mode is unaffected by Demo NLQ caps
        assert (
            client.post(
                "/api/auth/unlock",
                json={"passphrase": "demo-guard-pass"},
                headers={"X-Forwarded-For": "198.51.100.3"},
            ).status_code
            == 200
        )
        live_q = client.post(
            "/api/nlq/ask",
            json={"question": "Owner live question"},
            headers={"X-Forwarded-For": "198.51.100.3"},
        )
        assert live_q.status_code == 200
        assert live_q.json()["demo_remaining"] is None

    # 3. Cookie-drop Demo sandbox provisioning cap (5 new DBs / IP / 10 min)
    prov_store = VisitorSessionStore(demo_provision_ip_limit=5, demo_provision_window_seconds=600)
    prov_api, _, _, prov_demo_dir, _ = _build_hardened_app(
        tmp_path / "prov_cap",
        public_demo_enabled=True,
        pin_hash=pin_hash,
        store=prov_store,
        now_box=now_box,
    )
    flood_ip = {"X-Forwarded-For": "203.0.113.42"}
    saved_cookie: str | None = None
    with TestClient(prov_api) as client:
        for idx in range(5):
            client.cookies.clear()
            res = client.get("/api/bootstrap", headers=flood_ip)
            assert res.status_code == 200
            if idx == 4:
                saved_cookie = client.cookies.get(DEMO_SESSION_COOKIE_NAME)

        assert len(list(prov_demo_dir.glob("demo_*.db"))) == 5

        # 6th cookie-less request from the same IP -> 429 + Retry-After, zero 6th DB file created
        client.cookies.clear()
        capped = client.get("/api/bootstrap", headers=flood_ip)
        assert capped.status_code == 429
        assert int(capped.headers["retry-after"]) >= 1
        assert len(list(prov_demo_dir.glob("demo_*.db"))) == 5

        # Existing visitor carrying a valid Demo cookie from that same IP continues working seamlessly
        assert saved_cookie is not None
        client.cookies.set(DEMO_SESSION_COOKIE_NAME, saved_cookie)
        assert client.get("/api/bootstrap", headers=flood_ip).status_code == 200
        assert client.get("/api/sessions", headers=flood_ip).status_code == 200


def test_csrf_origin_and_sec_fetch_site_guard_on_mutating_api_routes(tmp_path: Path) -> None:
    """Verify 403 rejection on cross-site/null/mismatched Origin writes and pass on same-origin & reads."""
    api, _, _, _, _ = _build_hardened_app(
        tmp_path,
        public_demo_enabled=False,
        require_owner_auth=False,
    )

    session_payload = {
        "lake_name": "Pit 2",
        "starting_swim": "The Point",
        "start_time": "2026-06-15T06:00",
    }

    with TestClient(api) as client:
        # 1. Cross-site Sec-Fetch-Site -> 403 (with security headers still applied)
        cs_res = client.post(
            "/api/sessions",
            json=session_payload,
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert cs_res.status_code == 403
        assert cs_res.headers["x-frame-options"] == "DENY"
        assert cs_res.headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" in cs_res.headers

        # 2. Origin: null -> 403
        null_res = client.post(
            "/api/sessions",
            json=session_payload,
            headers={"Origin": "null"},
        )
        assert null_res.status_code == 403

        # 3. Mismatched host Origin -> 403
        evil_res = client.post(
            "/api/sessions",
            json=session_payload,
            headers={"Origin": "https://evil.example.com", "Host": "carp.example.com"},
        )
        assert evil_res.status_code == 403

        # 4. Mismatched scheme Origin behind HTTPS proxy -> 403
        scheme_res = client.post(
            "/api/sessions",
            json=session_payload,
            headers={
                "Origin": "http://carp.example.com",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "carp.example.com",
            },
        )
        assert scheme_res.status_code == 403

        # 5. Same-origin behind Cloud Run HTTPS proxy (including default port :443 normalization) -> 201
        ok_res = client.post(
            "/api/sessions",
            json=session_payload,
            headers={
                "Origin": "https://carp.example.com:443",
                "Sec-Fetch-Site": "same-origin",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "carp.example.com",
            },
        )
        assert ok_res.status_code == 201
        sid = ok_res.json()["id"]

        # 6. PATCH / DELETE also guarded against cross-site origins
        assert (
            client.patch(
                f"/api/sessions/{sid}",
                json={"notes": "spoofed"},
                headers={"Origin": "https://evil.example.com"},
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/sessions/{sid}",
                headers={"Sec-Fetch-Site": "cross-site"},
            ).status_code
            == 403
        )

        # 7. Read-only GET and headerless non-browser POST remain allowed
        assert client.get("/api/health", headers={"Origin": "https://evil.example.com"}).status_code == 200
        assert client.delete(f"/api/sessions/{sid}").status_code == 200


def test_security_headers_and_production_docs_suppression(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Verify CSP/X-Frame-Options/nosniff/Referrer-Policy/HTTPS HSTS and automatic /docs suppression."""
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>SPA</body></html>", encoding="utf-8")
    (dist_dir / "sw.js").write_text("// sw\n", encoding="utf-8")

    # 1. Local dev mode (docs enabled): /docs & /redoc work without CSP blocking Swagger CDN,
    #    while /api/*, /, and /sw.js enforce strict CSP + all security headers.
    dev_api, _, _, _, _ = _build_hardened_app(
        tmp_path / "dev",
        public_demo_enabled=False,
        require_owner_auth=False,
        frontend_dist_dir=dist_dir,
    )
    with TestClient(dev_api) as client:
        for path in ("/api/health", "/", "/sw.js"):
            http_res = client.get(path)
            assert http_res.status_code == 200
            assert http_res.headers["x-content-type-options"] == "nosniff"
            assert http_res.headers["x-frame-options"] == "DENY"
            assert http_res.headers["referrer-policy"] == "strict-origin-when-cross-origin"
            assert "default-src 'self'" in http_res.headers["content-security-policy"]
            assert "frame-ancestors 'none'" in http_res.headers["content-security-policy"]
            assert "strict-transport-security" not in http_res.headers

            https_res = client.get(path, headers={"X-Forwarded-Proto": "https"})
            assert (
                https_res.headers["strict-transport-security"]
                == "max-age=31536000; includeSubDomains"
            )

        # Local /docs, /redoc, /openapi.json remain reachable; CSP omitted only on Swagger/ReDoc UI
        docs_res = client.get("/docs")
        assert docs_res.status_code == 200
        assert docs_res.headers["x-frame-options"] == "DENY"
        assert "content-security-policy" not in docs_res.headers
        assert client.get("/redoc").status_code == 200
        assert "content-security-policy" not in client.get("/redoc").headers
        assert client.get("/openapi.json").status_code == 200

    # 2. Public Demo Mode -> /docs, /redoc, /openapi.json auto-disabled (404)
    demo_api, _, _, _, _ = _build_hardened_app(
        tmp_path / "demo_docs",
        public_demo_enabled=True,
        require_owner_auth=False,
    )
    with TestClient(demo_api) as client:
        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(doc_path).status_code == 404

    # 3. Private Lock Mode -> /docs, /redoc, /openapi.json auto-disabled (404)
    lock_api, _, _, _, _ = _build_hardened_app(
        tmp_path / "lock_docs",
        public_demo_enabled=False,
        require_owner_auth=True,
        pin_hash=hash_passphrase("lock-docs-pass", iterations=1000),
    )
    with TestClient(lock_api) as client:
        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            res = client.get(doc_path)
            assert res.status_code == 404
            assert res.headers["x-frame-options"] == "DENY"

    # 4. Explicit DISABLE_API_DOCS=true env var disables docs even in local dev mode
    monkeypatch.setenv(DISABLE_API_DOCS_ENV, "true")
    env_disabled_api, _, _, _, _ = _build_hardened_app(
        tmp_path / "env_disabled",
        public_demo_enabled=False,
        require_owner_auth=False,
    )
    with TestClient(env_disabled_api) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
