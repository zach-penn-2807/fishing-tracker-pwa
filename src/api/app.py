"""FastAPI application factory, global exception handlers, and health check endpoint."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.api.dependencies import ApiAppConfig, NLQLLMCaller
from src.api.routers.analytics import router as analytics_router
from src.api.routers.auth import router as auth_router
from src.api.routers.catches import router as catches_router
from src.api.routers.conditions import router as conditions_router
from src.api.routers.dev_tools import router as dev_tools_router
from src.api.routers.offline import router as offline_router
from src.api.routers.photos import router as photos_router
from src.api.routers.sessions import router as sessions_router
from src.api.session_store import VisitorSessionStore, default_session_store
from src.database.env import DEMO_SESSIONS_DIR, LIVE_DB_PATH, TEST_DB_PATH
from src.utils.auth import AuthConfig, load_auth_config
from src.utils.media import LOCAL_MEDIA_DIR, MediaQuotaError, MediaStorageError
from src.utils.nlq import GeminiConfig, load_gemini_config
from src.utils.notifications import NotificationConfig, UrlOpener
from src.utils.weather import UrlOpener as WeatherUrlOpener


class HealthResponseDTO(BaseModel):
    """Lightweight liveness check response."""

    status: str = "ok"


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
) -> FastAPI:
    """Create and configure the Dad Fishing PWA FastAPI application."""
    api = FastAPI(
        title="Dad Fishing PWA API",
        version="2.12.0",
        description="Stateless HTTP JSON API for Dad Fishing PWA.",
    )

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
    return api


app = create_app()
