"""FastAPI request context, HttpOnly cookie helpers, and mode/sandbox guard dependencies."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, HTTPException, Request, Response, status

from src.api.session_store import (
    DEFAULT_DEMO_COOKIE_TTL_SECONDS,
    DEMO_SESSION_COOKIE_NAME,
    ENV_MODE_COOKIE_NAME,
    VisitorSessionStore,
    default_session_store,
    extract_client_ip,
    sign_demo_session_id,
    verify_demo_session_token,
)
from src.database.db import init_db
from src.database.demo_sandbox import (
    DEMO_DB_PATH_STATE_KEY,
    DEMO_SESSION_ID_STATE_KEY,
    build_demo_db_path,
    provision_demo_sandbox,
)
from src.database.env import DEMO_SESSIONS_DIR, LIVE_DB_PATH, TEST_DB_PATH
from src.services.app_service import can_mutate_sandbox_data
from src.telemetry.store import (
    TelemetryStore,
    is_bot_user_agent,
    is_telemetry_opted_out,
)
from src.utils.auth import (
    DEFAULT_TOKEN_TTL_SECONDS,
    OWNER_TOKEN_COOKIE_NAME,
    AuthConfig,
    load_auth_config,
    verify_owner_token,
)
from src.utils.media import LOCAL_MEDIA_DIR
from src.utils.nlq import GeminiConfig, NLQQuerySpec, load_gemini_config
from src.utils.notifications import NotificationConfig, UrlOpener
from src.utils.weather import UrlOpener as WeatherUrlOpener

EnvMode = Literal["live", "test"]
_VALID_ENV_MODES = frozenset({"live", "test"})
NLQLLMCaller = Callable[[GeminiConfig, str, str, float], NLQQuerySpec | dict[str, Any] | str]


@dataclass
class ApiAppConfig:
    """Injectable runtime settings stored on ``app.state.api_config``."""

    live_db_path: Path = LIVE_DB_PATH
    test_db_path: Path = TEST_DB_PATH
    demo_dir: Path = DEMO_SESSIONS_DIR
    local_media_dir: Path = LOCAL_MEDIA_DIR
    session_store: VisitorSessionStore = field(default_factory=lambda: default_session_store)
    auth_config_loader: Callable[[], AuthConfig] = load_auth_config
    notify_config: NotificationConfig | None = None
    notify_opener: UrlOpener | None = None
    weather_opener: WeatherUrlOpener | None = None
    media_s3_client: Any | None = None
    nlq_config_loader: Callable[[], GeminiConfig | None] = load_gemini_config
    nlq_llm_caller: NLQLLMCaller | None = None
    now_provider: Callable[[], datetime] | None = None
    demo_session_count: int | None = None
    demo_rng_seed: int | None = None
    telemetry_store: TelemetryStore | None = None


@dataclass
class RequestContext:
    """Resolved per-request environment mode, DB target, and visitor state."""

    public_demo_enabled: bool
    is_demo_mode: bool
    is_test_mode: bool
    owner_unlock_configured: bool
    active_db_path: Path
    auth_config: AuthConfig
    client_ip: str
    is_https: bool
    demo_session_id: str | None
    visitor_state: dict[str, Any]
    lockout_state: dict[str, Any]
    live_db_path: Path
    test_db_path: Path
    demo_dir: Path
    local_media_dir: Path = LOCAL_MEDIA_DIR
    weather_opener: WeatherUrlOpener | None = None
    media_s3_client: Any | None = None
    nlq_config: GeminiConfig | None = None
    nlq_llm_caller: NLQLLMCaller | None = None
    now: datetime | None = None
    demo_session_count: int | None = None
    demo_rng_seed: int | None = None
    require_owner_auth: bool = False
    session_store: VisitorSessionStore = field(default_factory=lambda: default_session_store)
    telemetry_store: TelemetryStore | None = None
    telemetry_opt_out: bool = False
    user_agent: str = ""
    referrer_header: str = ""
    request_host: str = ""

    def media_kwargs(self) -> dict[str, Any]:
        """Return backend routing keyword arguments for media upload/cleanup helpers."""
        kwargs: dict[str, Any] = {
            "live_db_path": self.live_db_path,
            "demo_dir": self.demo_dir,
            "local_media_dir": self.local_media_dir,
        }
        if self.media_s3_client is not None:
            kwargs["s3_client"] = self.media_s3_client
        return kwargs


@dataclass
class AuthRequestContext:
    """Lightweight request context for unlock/lock endpoints (avoids wasteful Demo provisioning)."""

    public_demo_enabled: bool
    is_owner_unlocked: bool
    owner_unlock_configured: bool
    auth_config: AuthConfig
    client_ip: str
    is_https: bool
    demo_session_id: str | None
    demo_state: dict[str, Any] | None
    lockout_state: dict[str, Any]
    live_db_path: Path
    demo_dir: Path
    session_store: VisitorSessionStore
    notify_config: NotificationConfig | None
    notify_opener: UrlOpener | None
    now: datetime | None
    require_owner_auth: bool = False
    is_locked: bool = False
    telemetry_store: TelemetryStore | None = None
    telemetry_opt_out: bool = False
    user_agent: str = ""
    referrer_header: str = ""
    request_host: str = ""


def _extract_request_host(request: Request) -> str:
    """Resolve the external request host header for self-referrer filtering."""
    forwarded = request.headers.get("x-forwarded-host")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return (request.headers.get("host") or request.url.netloc or "").strip()


def should_record_demo_telemetry(ctx: RequestContext | AuthRequestContext) -> bool:
    """Return True strictly for non-bot, non-opted-out Public Demo requests with a store."""
    if ctx.telemetry_store is None or not ctx.demo_session_id:
        return False
    if isinstance(ctx, RequestContext):
        if not ctx.is_demo_mode:
            return False
    else:
        if not ctx.public_demo_enabled or ctx.is_owner_unlocked or ctx.is_locked:
            return False
    if ctx.telemetry_opt_out:
        return False
    return not is_bot_user_agent(ctx.user_agent)


def get_api_config(request: Request) -> ApiAppConfig:
    """Return the active ``ApiAppConfig`` attached to ``request.app.state``."""
    cfg = getattr(request.app.state, "api_config", None)
    if isinstance(cfg, ApiAppConfig):
        return cfg
    return ApiAppConfig()


def is_https_request(request: Request) -> bool:
    """Detect whether the external browser connection uses HTTPS (including behind Cloud Run)."""
    forwarded_proto = request.headers.get("x-forwarded-proto")
    if forwarded_proto:
        first_hop = forwarded_proto.split(",")[0].strip().lower()
        if first_hop:
            return first_hop == "https"
    return request.url.scheme.lower() == "https"


def set_owner_cookie(
    response: Response,
    token: str,
    *,
    secure: bool,
    max_age: int = DEFAULT_TOKEN_TTL_SECONDS,
) -> None:
    """Attach the 90-day HttpOnly signed owner unlock cookie."""
    response.set_cookie(
        key=OWNER_TOKEN_COOKIE_NAME,
        value=token,
        max_age=int(max_age),
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def clear_owner_cookie(response: Response, *, secure: bool) -> None:
    """Expire and remove the HttpOnly owner unlock cookie."""
    response.delete_cookie(
        key=OWNER_TOKEN_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def set_demo_cookie(
    response: Response,
    signed_token: str,
    *,
    secure: bool,
    max_age: int = DEFAULT_DEMO_COOKIE_TTL_SECONDS,
) -> None:
    """Attach or refresh the 60-minute HttpOnly signed Demo sandbox cookie."""
    response.set_cookie(
        key=DEMO_SESSION_COOKIE_NAME,
        value=signed_token,
        max_age=int(max_age),
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def clear_demo_cookie(response: Response, *, secure: bool) -> None:
    """Expire and remove the HttpOnly Demo sandbox cookie."""
    response.delete_cookie(
        key=DEMO_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def set_env_mode_cookie(
    response: Response,
    mode: EnvMode,
    *,
    secure: bool,
) -> None:
    """Attach the HttpOnly Live/Test environment selector cookie."""
    clean_mode = mode.strip().lower()
    if clean_mode not in _VALID_ENV_MODES:
        raise ValueError(f"Unsupported environment mode {mode!r}; expected 'live' or 'test'.")
    response.set_cookie(
        key=ENV_MODE_COOKIE_NAME,
        value=clean_mode,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def clear_env_mode_cookie(response: Response, *, secure: bool) -> None:
    """Expire and remove the HttpOnly Live/Test environment selector cookie."""
    response.delete_cookie(
        key=ENV_MODE_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def _read_test_mode_cookie(request: Request) -> bool:
    """Read ``fishing_env_mode`` cookie, strictly defaulting to Live (False) on any other value."""
    raw = (request.cookies.get(ENV_MODE_COOKIE_NAME) or "").strip().lower()
    return raw == "test"


def _resolve_existing_demo_state(
    request: Request,
    *,
    auth_config: AuthConfig,
    cfg: ApiAppConfig,
    now: datetime | None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Verify an existing Demo cookie and return ``(session_id, state)`` if still backed on disk."""
    raw_demo_cookie = request.cookies.get(DEMO_SESSION_COOKIE_NAME)
    verified_sid = verify_demo_session_token(
        raw_demo_cookie,
        auth_config.pin_hash,
        fallback_key=cfg.session_store.fallback_signing_key,
    )
    if not verified_sid:
        return None, None

    expected_path = build_demo_db_path(verified_sid, demo_dir=cfg.demo_dir)
    if not expected_path.exists():
        # Sandbox expired or was evicted from disk — drop stale memory record so fresh state is built
        cfg.session_store.drop_demo_state(verified_sid)
        return None, None

    state = cfg.session_store.get_demo_state(verified_sid, now=now)
    if state is None:
        state = {}
    state[DEMO_SESSION_ID_STATE_KEY] = verified_sid
    state[DEMO_DB_PATH_STATE_KEY] = str(expected_path)
    cfg.session_store.bind_demo_state(verified_sid, state, now=now)
    return verified_sid, state


def get_request_context(
    request: Request,
    response: Response,
) -> RequestContext:
    """Resolve Live / Test / isolated Demo Mode context from HttpOnly cookies and init DB."""
    cfg = get_api_config(request)
    now = cfg.now_provider() if cfg.now_provider is not None else None
    auth_config = cfg.auth_config_loader()
    nlq_config = cfg.nlq_config_loader()
    client_ip = extract_client_ip(
        request.headers,
        request.client.host if request.client else None,
    )
    https = is_https_request(request)
    user_agent = (request.headers.get("user-agent") or "").strip()
    referrer_header = (request.headers.get("referer") or "").strip()
    request_host = _extract_request_host(request)
    telemetry_opt_out = is_telemetry_opted_out(request.cookies, request.headers)
    lockout_state = cfg.session_store.get_lockout_state(client_ip, now=now)

    owner_token = request.cookies.get(OWNER_TOKEN_COOKIE_NAME)
    is_owner_unlocked = (
        auth_config.owner_unlock_configured
        and verify_owner_token(owner_token, auth_config.pin_hash, now=now)
    )

    # Fail-closed Private Lock Mode: Lock always wins over Public Demo & stays locked if hash missing.
    if auth_config.require_owner_auth and not is_owner_unlocked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Owner authentication required.",
        )

    effective_public_demo = auth_config.public_demo_enabled and not auth_config.require_owner_auth

    if not effective_public_demo or is_owner_unlocked:
        is_test_mode = _read_test_mode_cookie(request)
        active_db_path = cfg.test_db_path if is_test_mode else cfg.live_db_path
        init_db(active_db_path)
        return RequestContext(
            public_demo_enabled=effective_public_demo,
            is_demo_mode=False,
            is_test_mode=is_test_mode,
            owner_unlock_configured=auth_config.owner_unlock_configured,
            active_db_path=active_db_path,
            auth_config=auth_config,
            client_ip=client_ip,
            is_https=https,
            demo_session_id=None,
            visitor_state={},
            lockout_state=lockout_state,
            live_db_path=cfg.live_db_path,
            test_db_path=cfg.test_db_path,
            demo_dir=cfg.demo_dir,
            local_media_dir=cfg.local_media_dir,
            weather_opener=cfg.weather_opener,
            media_s3_client=cfg.media_s3_client,
            nlq_config=nlq_config,
            nlq_llm_caller=cfg.nlq_llm_caller,
            now=now,
            demo_session_count=cfg.demo_session_count,
            demo_rng_seed=cfg.demo_rng_seed,
            require_owner_auth=auth_config.require_owner_auth,
            session_store=cfg.session_store,
            telemetry_store=cfg.telemetry_store,
            telemetry_opt_out=telemetry_opt_out,
            user_agent=user_agent,
            referrer_header=referrer_header,
            request_host=request_host,
        )

    # Public Demo Mode (unauthenticated visitor or fail-safe unconfigured hash)
    _, existing_state = _resolve_existing_demo_state(
        request,
        auth_config=auth_config,
        cfg=cfg,
        now=now,
    )
    if existing_state is None:
        allowed, retry_after = cfg.session_store.consume_demo_provision_budget(
            client_ip,
            now=now,
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Too many Demo sandboxes created from this IP. "
                    f"Try again in {retry_after}s."
                ),
                headers={"Retry-After": str(retry_after)},
            )
    visitor_state: dict[str, Any] = existing_state if existing_state is not None else {}

    demo_db_path = provision_demo_sandbox(
        visitor_state,
        demo_dir=cfg.demo_dir,
        live_db_path=cfg.live_db_path,
        session_count=cfg.demo_session_count,
        rng_seed=cfg.demo_rng_seed,
        now=now,
    )
    final_sid = str(visitor_state[DEMO_SESSION_ID_STATE_KEY])
    cfg.session_store.bind_demo_state(final_sid, visitor_state, now=now)
    cfg.session_store.prune_stale(now=now)

    signed_demo_cookie = sign_demo_session_id(
        final_sid,
        auth_config.pin_hash,
        fallback_key=cfg.session_store.fallback_signing_key,
    )
    set_demo_cookie(response, signed_demo_cookie, secure=https)
    init_db(demo_db_path)

    return RequestContext(
        public_demo_enabled=True,
        is_demo_mode=True,
        is_test_mode=False,
        owner_unlock_configured=auth_config.owner_unlock_configured,
        active_db_path=demo_db_path,
        auth_config=auth_config,
        client_ip=client_ip,
        is_https=https,
        demo_session_id=final_sid,
        visitor_state=visitor_state,
        lockout_state=lockout_state,
        live_db_path=cfg.live_db_path,
        test_db_path=cfg.test_db_path,
        demo_dir=cfg.demo_dir,
        local_media_dir=cfg.local_media_dir,
        weather_opener=cfg.weather_opener,
        media_s3_client=cfg.media_s3_client,
        nlq_config=nlq_config,
        nlq_llm_caller=cfg.nlq_llm_caller,
        now=now,
        demo_session_count=cfg.demo_session_count,
        demo_rng_seed=cfg.demo_rng_seed,
        require_owner_auth=False,
        session_store=cfg.session_store,
        telemetry_store=cfg.telemetry_store,
        telemetry_opt_out=telemetry_opt_out,
        user_agent=user_agent,
        referrer_header=referrer_header,
        request_host=request_host,
    )


def get_auth_request_context(request: Request) -> AuthRequestContext:
    """Lightweight dependency for ``/api/auth/{unlock,lock}`` and locked ``/api/bootstrap``."""
    cfg = get_api_config(request)
    now = cfg.now_provider() if cfg.now_provider is not None else None
    auth_config = cfg.auth_config_loader()
    client_ip = extract_client_ip(
        request.headers,
        request.client.host if request.client else None,
    )
    https = is_https_request(request)
    user_agent = (request.headers.get("user-agent") or "").strip()
    referrer_header = (request.headers.get("referer") or "").strip()
    request_host = _extract_request_host(request)
    telemetry_opt_out = is_telemetry_opted_out(request.cookies, request.headers)
    lockout_state = cfg.session_store.get_lockout_state(client_ip, now=now)

    owner_token = request.cookies.get(OWNER_TOKEN_COOKIE_NAME)
    is_owner_unlocked = (
        auth_config.owner_unlock_configured
        and verify_owner_token(owner_token, auth_config.pin_hash, now=now)
    )
    effective_public_demo = auth_config.public_demo_enabled and not auth_config.require_owner_auth
    is_locked = auth_config.require_owner_auth and not is_owner_unlocked

    if auth_config.require_owner_auth:
        demo_sid, demo_state = None, None
    else:
        demo_sid, demo_state = _resolve_existing_demo_state(
            request,
            auth_config=auth_config,
            cfg=cfg,
            now=now,
        )

    return AuthRequestContext(
        public_demo_enabled=effective_public_demo,
        is_owner_unlocked=is_owner_unlocked,
        owner_unlock_configured=auth_config.owner_unlock_configured,
        auth_config=auth_config,
        client_ip=client_ip,
        is_https=https,
        demo_session_id=demo_sid,
        demo_state=demo_state,
        lockout_state=lockout_state,
        live_db_path=cfg.live_db_path,
        demo_dir=cfg.demo_dir,
        session_store=cfg.session_store,
        notify_config=cfg.notify_config,
        notify_opener=cfg.notify_opener,
        now=now,
        require_owner_auth=auth_config.require_owner_auth,
        is_locked=is_locked,
        telemetry_store=cfg.telemetry_store,
        telemetry_opt_out=telemetry_opt_out,
        user_agent=user_agent,
        referrer_header=referrer_header,
        request_host=request_host,
    )


def require_non_demo(
    ctx: RequestContext = Depends(get_request_context),
) -> RequestContext:
    """Guard dependency rejecting Public Demo visitors with HTTP 403."""
    if ctx.is_demo_mode:
        raise PermissionError("This action is disabled in Portfolio Demo Mode.")
    return ctx


def require_sandbox_writable(
    ctx: RequestContext = Depends(get_request_context),
) -> RequestContext:
    """Guard dependency permitting destructive Seed/Clear only in Test or Demo sandboxes (403 in Live)."""
    if not can_mutate_sandbox_data(ctx.is_test_mode, ctx.is_demo_mode):
        raise PermissionError(
            "Safety guard: destructive sandbox operations are disabled in Live Mode."
        )
    return ctx


def validate_photo_key_for_context(
    photo_key: str | None,
    ctx: RequestContext,
) -> str | None:
    """Validate photo_key path safety (400) and environment isolation prefix (403)."""
    if photo_key is None:
        return None
    cleaned = photo_key.strip()
    if not cleaned:
        return None

    if cleaned.startswith("/") or "\\" in cleaned:
        raise ValueError(f"Invalid photo key: {photo_key!r}")
    parts = cleaned.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Unsafe photo key: {photo_key!r}")

    if ctx.is_demo_mode:
        expected_prefix = f"demo/{ctx.active_db_path.stem}/"
        if not cleaned.startswith(expected_prefix):
            raise PermissionError("Photo key does not belong to the active Demo sandbox.")
    elif ctx.is_test_mode:
        if cleaned.startswith("live/") or cleaned.startswith("demo/"):
            raise PermissionError("Cross-environment photo keys are not allowed in Test Mode.")
    else:
        if cleaned.startswith("demo/") or cleaned.startswith("test/"):
            raise PermissionError("Sandbox photo keys are not allowed in Live Mode.")

    return cleaned
