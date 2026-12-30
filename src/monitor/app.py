"""Standalone FastAPI app for the OAuth 2.0–protected Carp Radar Demo monitoring dashboard."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from starlette.responses import Response

from src.monitor.config import MonitorAuthConfig, load_monitor_auth_config
from src.monitor.oauth import (
    MONITOR_OAUTH_STATE_COOKIE_NAME,
    MONITOR_SESSION_COOKIE_NAME,
    OAUTH_STATE_TTL_SECONDS,
    OAuthExchangeError,
    UrlOpener,
    build_google_authorize_url,
    create_monitor_session_token,
    create_oauth_state_token,
    exchange_code_for_verified_email,
    generate_oauth_state,
    generate_pkce_pair,
    is_email_allowed,
    verify_monitor_session_token,
    verify_oauth_state_token,
)
from src.monitor.views import (
    render_dashboard_page,
    render_forbidden_page,
    render_login_page,
    render_unconfigured_page,
)
from src.telemetry.config import load_telemetry_config
from src.telemetry.store import VALID_RANGE_KEYS, TelemetryRangeKey, TelemetryStore

_UNSET: Any = object()
_HSTS_HEADER = "max-age=31536000; includeSubDomains"
_CSP_HEADER = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "img-src 'self' data:; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


class MonitorHealthResponse(BaseModel):
    """Zero-DB Cloud Run liveness check payload."""

    status: str = "ok"


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto")
    if forwarded:
        first = forwarded.split(",")[0].strip().lower()
        if first:
            return first == "https"
    return request.url.scheme.lower() == "https"


def _resolve_base_url(request: Request, config: MonitorAuthConfig) -> str:
    if config.public_base_url:
        return config.public_base_url
    scheme = "https" if _is_https(request) else "http"
    forwarded_host = request.headers.get("x-forwarded-host")
    host = (
        forwarded_host.split(",")[0].strip()
        if forwarded_host
        else (request.headers.get("host") or request.url.netloc).strip()
    )
    return f"{scheme}://{host}"


def _extract_expected_origin(request: Request) -> tuple[str, str] | None:
    scheme = "https" if _is_https(request) else "http"
    forwarded_host = request.headers.get("x-forwarded-host")
    host = (
        forwarded_host.split(",")[0].strip()
        if forwarded_host
        else (request.headers.get("host") or request.url.netloc).strip()
    )
    if not host:
        return None
    parsed = urlsplit(f"{scheme}://{host.lower()}")
    if not parsed.hostname:
        return None
    netloc = parsed.hostname
    if parsed.port is not None and not (
        (scheme == "http" and parsed.port == 80) or (scheme == "https" and parsed.port == 443)
    ):
        netloc = f"{netloc}:{parsed.port}"
    return scheme, netloc


def _resolve_origin_header(raw: str) -> tuple[str, str] | None:
    cleaned = raw.strip().lower()
    if not cleaned or cleaned == "null":
        return None
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    netloc = parsed.hostname
    if parsed.port is not None and not (
        (parsed.scheme == "http" and parsed.port == 80)
        or (parsed.scheme == "https" and parsed.port == 443)
    ):
        netloc = f"{netloc}:{parsed.port}"
    return parsed.scheme, netloc


def _resolve_telemetry_store(
    telemetry_store: TelemetryStore | None | object,
) -> TelemetryStore | None:
    if telemetry_store is None:
        return None
    if telemetry_store is not _UNSET:
        return telemetry_store  # type: ignore[return-value]
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    cfg = load_telemetry_config()
    if cfg is None:
        return None
    return TelemetryStore(cfg)


def _normalize_range(raw: str | None) -> TelemetryRangeKey:
    cleaned = (raw or "7d").strip().lower()
    if cleaned in VALID_RANGE_KEYS:
        return cleaned  # type: ignore[return-value]
    return "7d"


def create_monitor_app(
    *,
    auth_config_loader: Callable[[], MonitorAuthConfig] = load_monitor_auth_config,
    telemetry_store: TelemetryStore | None | object = _UNSET,
    oauth_opener: UrlOpener | None = None,
    now_provider: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Create the standalone Google OAuth 2.0–protected monitoring FastAPI application."""
    api = FastAPI(
        title="Carp Radar Demo Monitor",
        version="3.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    resolved_store = _resolve_telemetry_store(telemetry_store)

    def _now() -> datetime | None:
        return now_provider() if now_provider is not None else None

    def _authenticated_email(request: Request, config: MonitorAuthConfig) -> str | None:
        token = request.cookies.get(MONITOR_SESSION_COOKIE_NAME)
        return verify_monitor_session_token(
            token,
            config.session_secret,
            allowed_emails=config.allowed_emails,
            now=_now(),
        )

    @api.middleware("http")
    async def _security_headers(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", _CSP_HEADER)
        if _is_https(request):
            response.headers.setdefault("Strict-Transport-Security", _HSTS_HEADER)
        if request.url.path != "/api/health":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @api.get("/api/health", response_model=MonitorHealthResponse)
    def health() -> MonitorHealthResponse:
        return MonitorHealthResponse(status="ok")

    @api.get("/login")
    def login_page(request: Request, error: str | None = None) -> Response:
        config = auth_config_loader()
        if not config.is_configured:
            missing = ", ".join(config.missing_fields())
            return HTMLResponse(
                render_unconfigured_page(reason=f"Missing OAuth config: {missing}"),
                status_code=503,
            )
        if _authenticated_email(request, config) is not None:
            return RedirectResponse(url="/", status_code=302)
        return HTMLResponse(render_login_page(error_message=error))

    @api.get("/auth/google/start")
    def auth_google_start(request: Request) -> Response:
        config = auth_config_loader()
        if not config.is_configured:
            missing = ", ".join(config.missing_fields())
            return HTMLResponse(
                render_unconfigured_page(reason=f"Missing OAuth config: {missing}"),
                status_code=503,
            )

        state = generate_oauth_state()
        verifier, challenge = generate_pkce_pair()
        state_cookie = create_oauth_state_token(
            state,
            verifier,
            config.session_secret,
            now=_now(),
        )
        redirect_uri = f"{_resolve_base_url(request, config)}/auth/google/callback"
        authorize_url = build_google_authorize_url(
            config,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=challenge,
        )
        resp = RedirectResponse(url=authorize_url, status_code=302)
        resp.set_cookie(
            key=MONITOR_OAUTH_STATE_COOKIE_NAME,
            value=state_cookie,
            max_age=OAUTH_STATE_TTL_SECONDS,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(request),
        )
        return resp

    @api.get("/auth/google/callback")
    def auth_google_callback(
        request: Request,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
    ) -> Response:
        config = auth_config_loader()
        if not config.is_configured:
            missing = ", ".join(config.missing_fields())
            return HTMLResponse(
                render_unconfigured_page(reason=f"Missing OAuth config: {missing}"),
                status_code=503,
            )

        https = _is_https(request)

        def _clear_state(resp: Response) -> Response:
            resp.delete_cookie(
                key=MONITOR_OAUTH_STATE_COOKIE_NAME,
                path="/",
                httponly=True,
                samesite="lax",
                secure=https,
            )
            return resp

        if error:
            return _clear_state(
                HTMLResponse(
                    render_login_page(error_message="Google sign-in was cancelled or denied."),
                    status_code=400,
                )
            )

        state_cookie = request.cookies.get(MONITOR_OAUTH_STATE_COOKIE_NAME)
        code_verifier = verify_oauth_state_token(
            state_cookie,
            state,
            config.session_secret,
            now=_now(),
        )
        if not code or not code_verifier:
            return _clear_state(
                HTMLResponse(
                    render_login_page(
                        error_message="Invalid or expired sign-in state. Please try again."
                    ),
                    status_code=400,
                )
            )

        redirect_uri = f"{_resolve_base_url(request, config)}/auth/google/callback"
        try:
            email, email_verified = exchange_code_for_verified_email(
                config,
                code=code,
                code_verifier=code_verifier,
                redirect_uri=redirect_uri,
                opener=oauth_opener,
            )
        except OAuthExchangeError as exc:
            return _clear_state(
                HTMLResponse(render_login_page(error_message=str(exc)), status_code=502)
            )

        if not email_verified:
            return _clear_state(
                HTMLResponse(
                    render_login_page(
                        error_message="Your Google account email must be verified to sign in."
                    ),
                    status_code=403,
                )
            )

        if not is_email_allowed(email, config.allowed_emails):
            return _clear_state(
                HTMLResponse(render_forbidden_page(email=email), status_code=403)
            )

        session_token = create_monitor_session_token(
            email,
            config.session_secret,
            ttl_seconds=config.session_ttl_seconds,
            now=_now(),
        )
        resp = RedirectResponse(url="/", status_code=302)
        resp.set_cookie(
            key=MONITOR_SESSION_COOKIE_NAME,
            value=session_token,
            max_age=config.session_ttl_seconds,
            path="/",
            httponly=True,
            samesite="lax",
            secure=https,
        )
        return _clear_state(resp)

    @api.post("/auth/logout")
    def auth_logout(request: Request) -> Response:
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site == "cross-site":
            return JSONResponse({"detail": "Cross-site logout rejected."}, status_code=403)
        raw_origin = request.headers.get("origin")
        if raw_origin is not None:
            provided = _resolve_origin_header(raw_origin)
            expected = _extract_expected_origin(request)
            if provided is None or expected is None or provided != expected:
                return JSONResponse({"detail": "Origin mismatch on logout."}, status_code=403)

        resp = RedirectResponse(url="/login", status_code=303)
        resp.delete_cookie(
            key=MONITOR_SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(request),
        )
        return resp

    @api.get("/")
    def dashboard(
        request: Request,
        range_param: str | None = Query(default="7d", alias="range"),
    ) -> Response:
        config = auth_config_loader()
        if not config.is_configured:
            missing = ", ".join(config.missing_fields())
            return HTMLResponse(
                render_unconfigured_page(reason=f"Missing OAuth config: {missing}"),
                status_code=503,
            )
        user_email = _authenticated_email(request, config)
        if user_email is None:
            return RedirectResponse(url="/login", status_code=302)
        if resolved_store is None:
            return HTMLResponse(
                render_unconfigured_page(
                    reason="Telemetry database is not configured (set TELEMETRY_DATABASE_URL & TELEMETRY_AUTH_TOKEN)."
                ),
                status_code=503,
            )

        summary = resolved_store.get_dashboard_summary(
            _normalize_range(range_param),
            now=_now(),
        )
        return HTMLResponse(render_dashboard_page(summary, user_email=user_email))

    @api.get("/api/summary")
    def api_summary(
        request: Request,
        range_param: str | None = Query(default="7d", alias="range"),
    ) -> Response:
        config = auth_config_loader()
        if not config.is_configured:
            missing = ", ".join(config.missing_fields())
            return JSONResponse(
                {"detail": f"Monitor OAuth not configured: {missing}"},
                status_code=503,
            )
        if _authenticated_email(request, config) is None:
            return JSONResponse({"detail": "Authentication required."}, status_code=401)
        if resolved_store is None:
            return JSONResponse(
                {"detail": "Telemetry database is not configured."},
                status_code=503,
            )
        summary = resolved_store.get_dashboard_summary(
            _normalize_range(range_param),
            now=_now(),
        )
        return JSONResponse(summary.to_dict())

    return api


app = create_monitor_app()
