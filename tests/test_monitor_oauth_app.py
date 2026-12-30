"""Headless tests for the standalone Google OAuth 2.0–protected monitoring dashboard service."""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from src.monitor.app import create_monitor_app
from src.monitor.config import (
    GOOGLE_OAUTH_CLIENT_ID_ENV,
    GOOGLE_OAUTH_CLIENT_SECRET_ENV,
    MONITOR_ALLOWED_EMAILS_ENV,
    MONITOR_SESSION_SECRET_ENV,
    MonitorAuthConfig,
    load_monitor_auth_config,
)
from src.monitor.oauth import (
    MONITOR_OAUTH_STATE_COOKIE_NAME,
    MONITOR_SESSION_COOKIE_NAME,
    create_monitor_session_token,
)
from src.telemetry.store import TelemetryStore

_SECRET = "s" * 48
_BASE_NOW = datetime(2026, 12, 30, 14, 0, tzinfo=UTC)


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _valid_config(*, allowed_emails: frozenset[str] = frozenset({"owner@example.com"})) -> MonitorAuthConfig:
    return MonitorAuthConfig(
        client_id="client-id.apps.googleusercontent.com",
        client_secret="client-secret-value",
        session_secret=_SECRET,
        allowed_emails=allowed_emails,
        public_base_url="https://carp-radar-monitor.run.app",
    )


def _make_fake_opener(
    *,
    email: str = "owner@example.com",
    email_verified: bool = True,
    captured_token_bodies: list[str] | None = None,
) -> Any:
    def _opener(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
        if "oauth2.googleapis.com/token" in req.full_url:
            if captured_token_bodies is not None and req.data is not None:
                captured_token_bodies.append(req.data.decode("utf-8"))
            return _FakeHttpResponse({"access_token": "fake-google-access-token"})
        if "openidconnect.googleapis.com/v1/userinfo" in req.full_url:
            return _FakeHttpResponse({"email": email, "email_verified": email_verified})
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    return _opener


def test_load_monitor_auth_config_validates_secret_and_allowlist() -> None:
    cfg = load_monitor_auth_config(
        environ={
            GOOGLE_OAUTH_CLIENT_ID_ENV: "cid",
            GOOGLE_OAUTH_CLIENT_SECRET_ENV: "csec",
            MONITOR_SESSION_SECRET_ENV: "short",
            MONITOR_ALLOWED_EMAILS_ENV: "Owner@Example.com, bad-entry",
        }
    )
    assert cfg.is_configured is False
    assert any(MONITOR_SESSION_SECRET_ENV in m for m in cfg.missing_fields())
    assert cfg.allowed_emails == frozenset({"owner@example.com"})


def test_unconfigured_monitor_fails_closed_503_and_health_stays_ok(tmp_path: Path) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    empty_cfg = MonitorAuthConfig(
        client_id="",
        client_secret="",
        session_secret="",
        allowed_emails=frozenset(),
    )
    app = create_monitor_app(auth_config_loader=lambda: empty_cfg, telemetry_store=store)
    client = TestClient(app)

    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/").status_code == 503
    assert client.get("/login").status_code == 503
    assert client.get("/api/summary").status_code == 503
    assert client.get("/auth/google/start").status_code == 503

    # OAuth configured but telemetry store missing -> /api/health ok, authenticated / -> 503
    app_no_db = create_monitor_app(auth_config_loader=_valid_config, telemetry_store=None)
    client_no_db = TestClient(app_no_db)
    token = create_monitor_session_token("owner@example.com", _SECRET, ttl_seconds=3600, now=_BASE_NOW)
    client_no_db.cookies.set(MONITOR_SESSION_COOKIE_NAME, token)
    assert client_no_db.get("/").status_code == 503
    assert client_no_db.get("/api/summary").status_code == 503
    store.close()


def test_unauthenticated_redirects_to_login_and_api_returns_401(tmp_path: Path) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    app = create_monitor_app(
        auth_config_loader=_valid_config,
        telemetry_store=store,
        now_provider=lambda: _BASE_NOW,
    )
    client = TestClient(app)

    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == "/login"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "no-store"
    assert "content-security-policy" in resp.headers

    api_resp = client.get("/api/summary")
    assert api_resp.status_code == 401
    store.close()


def test_google_oauth_pkce_state_flow_sets_secure_cookie_and_renders_escaped_dashboard(
    tmp_path: Path,
) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    store.record_visit(
        "sid_demo_1",
        client_ip="198.51.100.7",
        user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
        referrer="https://evil.example/<script>alert(1)</script>",
        landing_path="/",
        now=_BASE_NOW - timedelta(hours=1),
    )
    store.record_beacon(
        "sid_demo_1",
        active_seconds=125,
        events=[("tab_view", "explore"), ("subtab_view", "explore:ask")],
        now=_BASE_NOW - timedelta(minutes=55),
    )
    store.record_nlq_query(
        "sid_demo_1",
        question="<script>alert('xss')</script> best bait?",
        outcome="live_ok",
        from_cache=False,
        latency_ms=310,
        now=_BASE_NOW - timedelta(minutes=50),
    )

    token_bodies: list[str] = []
    app = create_monitor_app(
        auth_config_loader=_valid_config,
        telemetry_store=store,
        oauth_opener=_make_fake_opener(captured_token_bodies=token_bodies),
        now_provider=lambda: _BASE_NOW,
    )
    client = TestClient(app, base_url="https://carp-radar-monitor.run.app")

    start = client.get("/auth/google/start", follow_redirects=False)
    assert start.status_code == 302
    auth_location = start.headers["location"]
    assert auth_location.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(auth_location).query)
    state = params["state"][0]
    assert params["code_challenge_method"] == ["S256"]
    assert MONITOR_OAUTH_STATE_COOKIE_NAME in start.headers.get("set-cookie", "")
    assert "HttpOnly" in start.headers.get("set-cookie", "")
    assert "Secure" in start.headers.get("set-cookie", "")

    # Tampered state rejected with 400
    bad_cb = client.get(f"/auth/google/callback?code=abc&state=wrong-{state}", follow_redirects=False)
    assert bad_cb.status_code == 400

    # Restart flow and complete valid callback
    start2 = client.get("/auth/google/start", follow_redirects=False)
    state2 = urllib.parse.parse_qs(urllib.parse.urlsplit(start2.headers["location"]).query)["state"][0]
    cb = client.get(f"/auth/google/callback?code=good-code&state={state2}", follow_redirects=False)
    assert cb.status_code == 302
    assert cb.headers["location"] == "/"
    set_cookie = cb.headers.get("set-cookie", "")
    assert MONITOR_SESSION_COOKIE_NAME in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    assert "SameSite=lax" in set_cookie or "SameSite=Lax" in set_cookie
    assert any("code_verifier=" in body for body in token_bodies)

    dash = client.get("/?range=7d")
    assert dash.status_code == 200
    html_body = dash.text
    assert "Carp Radar Demo Monitor" in html_body
    assert "2m 05s" in html_body
    assert "owner@example.com" in html_body
    assert "<script>alert('xss')</script>" not in html_body
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_body
    assert "<script>alert(1)</script>" not in html_body

    summary = client.get("/api/summary?range=24h")
    assert summary.status_code == 200
    assert summary.json()["kpis"]["total_visits"] == 1
    assert summary.json()["kpis"]["nlq_live_queries"] == 1

    # CSRF check on logout
    bad_logout = client.post(
        "/auth/logout",
        headers={"Origin": "https://attacker.example"},
        follow_redirects=False,
    )
    assert bad_logout.status_code == 403

    good_logout = client.post(
        "/auth/logout",
        headers={"Origin": "https://carp-radar-monitor.run.app"},
        follow_redirects=False,
    )
    assert good_logout.status_code == 303
    assert good_logout.headers["location"] == "/login"
    store.close()


def test_oauth_rejects_unverified_and_non_allowlisted_emails_and_revokes_removed_users(
    tmp_path: Path,
) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")

    # 1. Unverified email -> 403
    app_unverified = create_monitor_app(
        auth_config_loader=_valid_config,
        telemetry_store=store,
        oauth_opener=_make_fake_opener(email="owner@example.com", email_verified=False),
        now_provider=lambda: _BASE_NOW,
    )
    c1 = TestClient(app_unverified)
    s1 = c1.get("/auth/google/start", follow_redirects=False)
    st1 = urllib.parse.parse_qs(urllib.parse.urlsplit(s1.headers["location"]).query)["state"][0]
    assert c1.get(f"/auth/google/callback?code=c&state={st1}").status_code == 403

    # 2. Non-allowlisted email -> 403
    app_other = create_monitor_app(
        auth_config_loader=_valid_config,
        telemetry_store=store,
        oauth_opener=_make_fake_opener(email="stranger@example.com", email_verified=True),
        now_provider=lambda: _BASE_NOW,
    )
    c2 = TestClient(app_other)
    s2 = c2.get("/auth/google/start", follow_redirects=False)
    st2 = urllib.parse.parse_qs(urllib.parse.urlsplit(s2.headers["location"]).query)["state"][0]
    r2 = c2.get(f"/auth/google/callback?code=c&state={st2}")
    assert r2.status_code == 403
    assert "stranger@example.com" in r2.text

    # 3. Removing email from allowlist invalidates an existing signed session cookie immediately
    allowed = [frozenset({"owner@example.com"})]
    app_revoke = create_monitor_app(
        auth_config_loader=lambda: _valid_config(allowed_emails=allowed[0]),
        telemetry_store=store,
        now_provider=lambda: _BASE_NOW,
    )
    c3 = TestClient(app_revoke)
    tok = create_monitor_session_token("owner@example.com", _SECRET, ttl_seconds=3600, now=_BASE_NOW)
    c3.cookies.set(MONITOR_SESSION_COOKIE_NAME, tok)
    assert c3.get("/api/summary").status_code == 200

    allowed[0] = frozenset({"someone-else@example.com"})
    assert c3.get("/api/summary").status_code == 401
    assert c3.get("/", follow_redirects=False).status_code == 302
    store.close()
