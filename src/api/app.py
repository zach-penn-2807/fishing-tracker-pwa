"""FastAPI application factory, global exception handlers, static SPA/SW hooks, and health check."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.responses import Response

from src.api.dependencies import ApiAppConfig, NLQLLMCaller, is_https_request
from src.api.routers.analytics import router as analytics_router
from src.api.routers.auth import router as auth_router
from src.api.routers.catches import router as catches_router
from src.api.routers.conditions import router as conditions_router
from src.api.routers.dev_tools import router as dev_tools_router
from src.api.routers.offline import router as offline_router
from src.api.routers.photos import router as photos_router
from src.api.routers.sessions import router as sessions_router
from src.api.routers.telemetry import router as telemetry_router
from src.api.session_store import VisitorSessionStore, default_session_store
from src.database.env import DEMO_SESSIONS_DIR, LIVE_DB_PATH, TEST_DB_PATH
from src.telemetry.config import load_telemetry_config
from src.telemetry.store import TelemetryStore
from src.utils.auth import AuthConfig, load_auth_config
from src.utils.env_loader import get_env_value
from src.utils.media import LOCAL_MEDIA_DIR, MediaQuotaError, MediaStorageError
from src.utils.nlq import GeminiConfig, load_gemini_config
from src.utils.notifications import NotificationConfig, UrlOpener
from src.utils.weather import UrlOpener as WeatherUrlOpener

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_FRONTEND_DIST_DIR = REPO_ROOT / "frontend" / "dist"
FRONTEND_DIST_ENV_VAR = "FRONTEND_DIST_DIR"
DISABLE_API_DOCS_ENV = "DISABLE_API_DOCS"

_UNSET: Any = object()
_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_MUTATING_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_DOCS_CSP_EXEMPT_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc"})
_DISABLED_DOCS_SPA_PATHS = frozenset({"docs", "docs/oauth2-redirect", "redoc", "openapi.json"})
_SW_CACHE_CONTROL = "no-cache, no-store, must-revalidate"
_SPA_HTML_CACHE_CONTROL = "no-cache"
_IMMUTABLE_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"
_EXPLICIT_STATIC_MEDIA_TYPES: dict[str, str] = {
    ".webmanifest": "application/manifest+json",
}
_HSTS_HEADER_VALUE = "max-age=31536000; includeSubDomains"
_CSP_HEADER_VALUE = (
    "default-src 'self'; "
    "img-src 'self' blob: data:; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "base-uri 'self'"
)


class _ImmutableStaticFiles(StaticFiles):
    """StaticFiles mount adding immutable 1-year cache headers to hashed bundle assets."""

    async def get_response(self, path: str, scope: Any) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = _IMMUTABLE_ASSET_CACHE_CONTROL
        return response


def _resolve_frontend_dist_dir(
    frontend_dist_dir: Path | str | None | object,
) -> Path | None:
    """Resolve an active built SPA directory (containing index.html), or None if absent/disabled."""
    if frontend_dist_dir is None:
        return None
    if frontend_dist_dir is _UNSET:
        env_override = os.environ.get(FRONTEND_DIST_ENV_VAR, "").strip()
        if env_override:
            candidate = Path(env_override)
        elif os.environ.get("PYTEST_CURRENT_TEST"):
            return None
        else:
            candidate = DEFAULT_FRONTEND_DIST_DIR
    else:
        candidate = Path(frontend_dist_dir)  # type: ignore[arg-type]

    if not candidate.is_dir():
        return None
    resolved = candidate.resolve()
    if not (resolved / "index.html").is_file():
        return None
    return resolved


def _is_unsafe_spa_path(full_path: str) -> bool:
    """Return True if a requested SPA path contains traversal segments or illegal characters."""
    if "\x00" in full_path or "\\" in full_path:
        return True
    return any(part == ".." for part in full_path.split("/"))


def _resolve_safe_dist_file(dist_root: Path, full_path: str) -> Path | None:
    """Resolve a regular file strictly inside ``dist_root``, returning None if missing or outside."""
    cleaned = full_path.lstrip("/")
    if not cleaned:
        return None
    try:
        candidate = (dist_root / cleaned).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(dist_root):
        return None
    if candidate.is_file():
        return candidate
    return None


def _resolve_docs_enabled(
    enable_docs: bool | None,
    auth_config_loader: Callable[[], AuthConfig],
) -> bool:
    """Disable Swagger/ReDoc/OpenAPI routes automatically in production modes unless overridden."""
    if enable_docs is not None:
        return bool(enable_docs)
    raw_disable = get_env_value(DISABLE_API_DOCS_ENV)
    if raw_disable.lower() in _TRUTHY_VALUES:
        return False
    auth_cfg = auth_config_loader()
    return not (auth_cfg.public_demo_enabled or auth_cfg.require_owner_auth)


def _normalize_origin_pair(scheme: str, netloc: str) -> tuple[str, str] | None:
    """Normalize an HTTP(S) (scheme, host[:port]) pair, stripping default ports."""
    clean_scheme = scheme.strip().lower()
    clean_netloc = netloc.strip().lower()
    if clean_scheme not in ("http", "https") or not clean_netloc:
        return None
    try:
        parsed = urlsplit(f"{clean_scheme}://{clean_netloc}")
    except ValueError:
        return None
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        return None
    if parsed.path or parsed.query or parsed.fragment:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    if (
        port is None
        or (clean_scheme == "http" and port == 80)
        or (clean_scheme == "https" and port == 443)
    ):
        return clean_scheme, host
    return clean_scheme, f"{host}:{port}"


def _parse_origin_header(raw_origin: str) -> tuple[str, str] | None:
    """Parse and normalize a browser Origin header, rejecting 'null' or malformed values."""
    cleaned = raw_origin.strip()
    if not cleaned or cleaned.lower() == "null":
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return None
    return _normalize_origin_pair(parsed.scheme, parsed.netloc)


def _extract_expected_origin(request: Request) -> tuple[str, str] | None:
    """Compute the effective external origin of this request (Cloud Run proxy-aware)."""
    scheme = "https" if is_https_request(request) else "http"
    forwarded_host = request.headers.get("x-forwarded-host")
    if forwarded_host:
        first_host = forwarded_host.split(",")[0].strip()
        if first_host:
            return _normalize_origin_pair(scheme, first_host)
    host_header = (request.headers.get("host") or "").strip()
    if host_header:
        return _normalize_origin_pair(scheme, host_header)
    return _normalize_origin_pair(scheme, request.url.netloc)


class HealthResponseDTO(BaseModel):
    """Lightweight liveness check response."""

    status: str = "ok"


def _resolve_telemetry_store(
    telemetry_store: TelemetryStore | None | object,
) -> TelemetryStore | None:
    """Resolve an optional isolated Demo telemetry store (disabled under pytest unless injected)."""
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


def create_app(
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    test_db_path: Path | str = TEST_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    session_store: VisitorSessionStore | None = None,
    auth_config_loader: Callable[[], AuthConfig] = load_auth_config,
    notify_config: NotificationConfig | None = None,
    notify_opener: UrlOpener | None = None,
    weather_opener: WeatherUrlOpener | None = None,
    media_s3_client: Any | None = None,
    nlq_config_loader: Callable[[], GeminiConfig | None] = load_gemini_config,
    nlq_llm_caller: NLQLLMCaller | None = None,
    now_provider: Callable[[], datetime] | None = None,
    demo_session_count: int | None = None,
    demo_rng_seed: int | None = None,
    frontend_dist_dir: Path | str | None | object = _UNSET,
    enable_docs: bool | None = None,
    telemetry_store: TelemetryStore | None | object = _UNSET,
) -> FastAPI:
    """Create and configure the Dad Fishing PWA FastAPI application."""
    docs_enabled = _resolve_docs_enabled(enable_docs, auth_config_loader)
    api = FastAPI(
        title="Carp Radar (Dad Fishing PWA) API",
        version="3.0.0",
        description="Stateless HTTP JSON API for Carp Radar (Dad Fishing PWA).",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    # Register CSRF guard before Security Headers so Security Headers stays outermost
    # and decorates every response (including 401/403/404/429 error responses).
    @api.middleware("http")
    async def _csrf_origin_guard(request: Request, call_next: Any) -> Response:
        path = request.url.path
        is_api_path = path == "/api" or path.startswith("/api/")
        if is_api_path and request.method.upper() in _MUTATING_HTTP_METHODS:
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site == "cross-site":
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Cross-site requests are forbidden."},
                )
            raw_origin = request.headers.get("origin")
            if raw_origin is not None:
                provided_origin = _parse_origin_header(raw_origin)
                expected_origin = _extract_expected_origin(request)
                if (
                    provided_origin is None
                    or expected_origin is None
                    or provided_origin != expected_origin
                ):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Origin mismatch on mutating API request."},
                    )
        return await call_next(request)

    @api.middleware("http")
    async def _security_headers_middleware(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if is_https_request(request):
            response.headers.setdefault("Strict-Transport-Security", _HSTS_HEADER_VALUE)
        if not (docs_enabled and request.url.path in _DOCS_CSP_EXEMPT_PATHS):
            response.headers.setdefault("Content-Security-Policy", _CSP_HEADER_VALUE)
        return response

    api.state.api_config = ApiAppConfig(
        live_db_path=Path(live_db_path),
        test_db_path=Path(test_db_path),
        demo_dir=Path(demo_dir),
        local_media_dir=Path(local_media_dir),
        session_store=session_store if session_store is not None else default_session_store,
        auth_config_loader=auth_config_loader,
        notify_config=notify_config,
        notify_opener=notify_opener,
        weather_opener=weather_opener,
        media_s3_client=media_s3_client,
        nlq_config_loader=nlq_config_loader,
        nlq_llm_caller=nlq_llm_caller,
        now_provider=now_provider,
        demo_session_count=demo_session_count,
        demo_rng_seed=demo_rng_seed,
        telemetry_store=_resolve_telemetry_store(telemetry_store),
    )

    # MediaQuotaError subclasses ValueError — register it explicitly so it maps to 429, not 400.
    @api.exception_handler(MediaQuotaError)
    async def _handle_media_quota_error(
        _request: Request,
        exc: MediaQuotaError,
    ) -> JSONResponse:
        return JSONResponse(status_code=429, content={"detail": str(exc)})

    @api.exception_handler(MediaStorageError)
    async def _handle_media_storage_error(
        _request: Request,
        exc: MediaStorageError,
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @api.exception_handler(ValueError)
    async def _handle_value_error(
        _request: Request,
        exc: ValueError,
    ) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @api.exception_handler(PermissionError)
    async def _handle_permission_error(
        _request: Request,
        exc: PermissionError,
    ) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @api.exception_handler(LookupError)
    async def _handle_lookup_error(
        _request: Request,
        exc: LookupError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @api.get("/api/health", response_model=HealthResponseDTO, tags=["health"])
    def get_health() -> HealthResponseDTO:
        """Zero-DB liveness pulse check."""
        return HealthResponseDTO(status="ok")

    api.include_router(auth_router)
    api.include_router(sessions_router)
    api.include_router(catches_router)
    api.include_router(photos_router)
    api.include_router(conditions_router)
    api.include_router(analytics_router)
    api.include_router(offline_router)
    api.include_router(dev_tools_router)
    api.include_router(telemetry_router)

    active_dist_dir = _resolve_frontend_dist_dir(frontend_dist_dir)

    @api.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_service_worker() -> FileResponse:
        """Serve the root-scoped Service Worker strictly from the built frontend dist."""
        if active_dist_dir is not None:
            sw_path = active_dist_dir / "sw.js"
            if sw_path.is_file():
                return FileResponse(
                    sw_path,
                    media_type="application/javascript",
                    headers={
                        "Service-Worker-Allowed": "/",
                        "Cache-Control": _SW_CACHE_CONTROL,
                    },
                )
        raise LookupError("Service worker script not found.")

    if active_dist_dir is not None:
        assets_dir = active_dist_dir / "assets"
        if assets_dir.is_dir():
            api.mount(
                "/assets",
                _ImmutableStaticFiles(directory=str(assets_dir)),
                name="spa-assets",
            )

        index_html_path = active_dist_dir / "index.html"

        @api.api_route(
            "/{full_path:path}",
            methods=["GET", "HEAD"],
            include_in_schema=False,
        )
        def serve_spa(full_path: str) -> FileResponse:
            """Serve built SPA static files safely and fall back to index.html for client routes."""
            if full_path == "api" or full_path.startswith("api/"):
                raise LookupError("Not found.")
            if full_path == "assets" or full_path.startswith("assets/"):
                raise LookupError("Not found.")
            if not docs_enabled and full_path.rstrip("/") in _DISABLED_DOCS_SPA_PATHS:
                raise LookupError("Not found.")
            if _is_unsafe_spa_path(full_path):
                raise LookupError("Not found.")

            static_file = _resolve_safe_dist_file(active_dist_dir, full_path)
            if static_file is not None:
                media_type = _EXPLICIT_STATIC_MEDIA_TYPES.get(static_file.suffix.lower())
                return FileResponse(static_file, media_type=media_type)

            return FileResponse(
                index_html_path,
                media_type="text/html",
                headers={"Cache-Control": _SPA_HTML_CACHE_CONTROL},
            )

    return api


app = create_app()
