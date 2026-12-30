"""Bootstrap and stateless HTTP Owner Auth endpoints (``/api/bootstrap``, ``/api/auth/*``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.api.dependencies import (
    AuthRequestContext,
    clear_demo_cookie,
    clear_env_mode_cookie,
    clear_owner_cookie,
    get_auth_request_context,
    get_request_context,
    set_owner_cookie,
    should_record_demo_telemetry,
)
from src.database.db import get_active_session, get_tackle_options
from src.database.demo_sandbox import release_demo_sandbox
from src.database.env import get_environment_label
from src.services.analytics_service import get_demo_nlq_remaining
from src.services.app_service import (
    format_media_storage_status,
    format_nlq_status,
    format_storage_status,
    handle_owner_lock,
    handle_owner_unlock_submit,
)
from src.utils.auth import get_lockout_status
from src.utils.notifications import notify_global_unlock_throttle

router = APIRouter(prefix="/api", tags=["auth", "bootstrap"])


class ActiveStintSummaryDTO(BaseModel):
    """Compact representation of the active session's currently open swim stint."""

    id: int
    session_id: int
    swim_name: str
    started_at: str
    ended_at: str | None = None


class ActiveSessionSummaryDTO(BaseModel):
    """Compact representation of the active fishing session for first-paint hydration."""

    id: int
    lake_name: str
    start_time: str
    end_time: str | None = None
    notes: str = ""
    active_stint: ActiveStintSummaryDTO | None = None


class BootstrapStatusDTO(BaseModel):
    """Secret-free, Demo-masked backend status descriptors."""

    storage: str
    media: str
    nlq: str


class BootstrapTackleDTO(BaseModel):
    """Autocomplete options fetched in one DB connection on initial app boot."""

    lakes: list[str]
    swims_by_lake: dict[str, list[str]]
    baits: list[str]
    rigs: list[str]


class BootstrapResponseDTO(BaseModel):
    """Initial application hydration payload returned by ``GET /api/bootstrap``."""

    public_demo_enabled: bool
    require_owner_auth: bool = False
    is_locked: bool = False
    is_demo_mode: bool
    is_test_mode: bool
    owner_unlock_configured: bool
    environment_label: str
    status: BootstrapStatusDTO
    active_session: ActiveSessionSummaryDTO | None
    tackle: BootstrapTackleDTO
    demo_nlq_remaining: int | None


class OwnerUnlockRequest(BaseModel):
    """Passphrase submission payload for ``POST /api/auth/unlock``."""

    passphrase: str = Field(..., min_length=1)


class LockoutStatusDTO(BaseModel):
    """Current IP-keyed failed-attempt lockout state."""

    is_locked: bool
    failed_attempts: int
    remaining_seconds: int


class OwnerUnlockResponseDTO(BaseModel):
    """Structured outcome returned by ``POST /api/auth/unlock``."""

    success: bool
    message: str
    is_demo_mode: bool
    is_test_mode: bool
    lockout: LockoutStatusDTO


class OwnerLockResponseDTO(BaseModel):
    """Structured outcome returned by ``POST /api/auth/lock``."""

    success: bool
    message: str
    public_demo_enabled: bool
    require_owner_auth: bool = False
    is_locked: bool = False
    is_demo_mode: bool
    is_test_mode: bool


def _serialize_active_session(raw: dict | None) -> ActiveSessionSummaryDTO | None:
    if not raw:
        return None
    raw_stint = raw.get("active_stint")
    stint_dto = (
        ActiveStintSummaryDTO(
            id=int(raw_stint["id"]),
            session_id=int(raw_stint["session_id"]),
            swim_name=str(raw_stint["swim_name"]),
            started_at=str(raw_stint["started_at"]),
            ended_at=raw_stint.get("ended_at"),
        )
        if raw_stint
        else None
    )
    return ActiveSessionSummaryDTO(
        id=int(raw["id"]),
        lake_name=str(raw["lake_name"]),
        start_time=str(raw["start_time"]),
        end_time=raw.get("end_time"),
        notes=str(raw.get("notes") or ""),
        active_stint=stint_dto,
    )


@router.get("/bootstrap", response_model=BootstrapResponseDTO)
def get_bootstrap(
    request: Request,
    response: Response,
    auth_ctx: AuthRequestContext = Depends(get_auth_request_context),
) -> BootstrapResponseDTO:
    """Return mode flags, secret-free status, active session, tackle options, and Demo NLQ quota.

    When Private Lock Mode is active and the caller is unauthenticated, returns a stripped-down
    Locked payload immediately with zero DB initialization or cloud/storage leakage.
    """
    if auth_ctx.is_locked:
        return BootstrapResponseDTO(
            public_demo_enabled=False,
            require_owner_auth=True,
            is_locked=True,
            is_demo_mode=False,
            is_test_mode=False,
            owner_unlock_configured=auth_ctx.owner_unlock_configured,
            environment_label="Locked",
            status=BootstrapStatusDTO(
                storage="Locked",
                media="Locked",
                nlq="Locked",
            ),
            active_session=None,
            tackle=BootstrapTackleDTO(
                lakes=[],
                swims_by_lake={},
                baits=[],
                rigs=[],
            ),
            demo_nlq_remaining=None,
        )

    ctx = get_request_context(request, response)
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_visit(
            ctx.demo_session_id,
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            referrer=ctx.referrer_header or None,
            landing_path="/",
            self_hosts=(ctx.request_host,) if ctx.request_host else (),
            now=ctx.now,
        )
    active_raw = get_active_session(db_path=ctx.active_db_path)
    tackle_raw = get_tackle_options(db_path=ctx.active_db_path)

    storage_label = format_storage_status(
        ctx.active_db_path,
        live_db_path=ctx.live_db_path,
        is_demo_mode=ctx.is_demo_mode,
    )
    media_label = format_media_storage_status(
        ctx.active_db_path,
        live_db_path=ctx.live_db_path,
        demo_dir=ctx.demo_dir,
        is_demo_mode=ctx.is_demo_mode,
    )
    nlq_label = format_nlq_status(is_demo_mode=ctx.is_demo_mode)

    return BootstrapResponseDTO(
        public_demo_enabled=ctx.public_demo_enabled,
        require_owner_auth=ctx.require_owner_auth,
        is_locked=False,
        is_demo_mode=ctx.is_demo_mode,
        is_test_mode=ctx.is_test_mode,
        owner_unlock_configured=ctx.owner_unlock_configured,
        environment_label=get_environment_label(
            ctx.is_test_mode,
            is_demo_mode=ctx.is_demo_mode,
        ),
        status=BootstrapStatusDTO(
            storage=storage_label,
            media=media_label,
            nlq=nlq_label,
        ),
        active_session=_serialize_active_session(active_raw),
        tackle=BootstrapTackleDTO(
            lakes=list(tackle_raw["lakes"]),
            swims_by_lake=dict(tackle_raw["swims_by_lake"]),
            baits=list(tackle_raw["baits"]),
            rigs=list(tackle_raw["rigs"]),
        ),
        demo_nlq_remaining=get_demo_nlq_remaining(
            ctx.visitor_state,
            is_demo_mode=ctx.is_demo_mode,
        ),
    )


@router.post(
    "/auth/unlock",
    response_model=OwnerUnlockResponseDTO,
    responses={
        401: {"model": OwnerUnlockResponseDTO},
        429: {"model": OwnerUnlockResponseDTO},
        503: {"model": OwnerUnlockResponseDTO},
    },
)
def post_auth_unlock(
    payload: OwnerUnlockRequest,
    response: Response,
    ctx: AuthRequestContext = Depends(get_auth_request_context),
) -> OwnerUnlockResponseDTO | JSONResponse:
    """Verify owner passphrase, enforce global + per-IP lockouts, release Demo sandbox, and set cookie."""
    if not ctx.owner_unlock_configured:
        unconfigured = OwnerUnlockResponseDTO(
            success=False,
            message="Owner Live Mode unlock is not configured on this server.",
            is_demo_mode=ctx.public_demo_enabled,
            is_test_mode=False,
            lockout=LockoutStatusDTO(
                is_locked=False,
                failed_attempts=0,
                remaining_seconds=0,
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=unconfigured.model_dump(),
        )

    globally_throttled, global_retry = ctx.session_store.check_global_unlock_throttle(
        now=ctx.now,
    )
    if globally_throttled:
        ip_status = get_lockout_status(ctx.lockout_state, now=ctx.now)
        retry_seconds = max(1, global_retry, ip_status.remaining_seconds)
        throttled_body = OwnerUnlockResponseDTO(
            success=False,
            message=f"Too many failed attempts across this service. Try again in {retry_seconds}s.",
            is_demo_mode=ctx.public_demo_enabled and not ctx.is_owner_unlocked,
            is_test_mode=False,
            lockout=LockoutStatusDTO(
                is_locked=True,
                failed_attempts=ip_status.failed_attempts,
                remaining_seconds=retry_seconds,
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=throttled_body.model_dump(),
            headers={"Retry-After": str(retry_seconds)},
        )

    def _apply_owner_cookies(token: str) -> None:
        set_owner_cookie(response, token, secure=ctx.is_https)
        clear_demo_cookie(response, secure=ctx.is_https)
        clear_env_mode_cookie(response, secure=ctx.is_https)

    was_ip_locked = get_lockout_status(ctx.lockout_state, now=ctx.now).is_locked
    result = handle_owner_unlock_submit(
        payload.passphrase,
        ctx.auth_config.pin_hash,
        ctx.lockout_state,
        demo_dir=ctx.demo_dir,
        now=ctx.now,
        notify_config=ctx.notify_config,
        notify_opener=ctx.notify_opener,
        on_cookie_set=_apply_owner_cookies,
    )

    if result.success and result.token:
        # Release any active visitor Demo sandbox (and photos) bound to fishing_demo_sid
        if ctx.demo_state is not None:
            release_demo_sandbox(ctx.demo_state, demo_dir=ctx.demo_dir)
        ctx.session_store.drop_demo_state(ctx.demo_session_id)
        return OwnerUnlockResponseDTO(
            success=True,
            message=result.message,
            is_demo_mode=False,
            is_test_mode=False,
            lockout=LockoutStatusDTO(
                is_locked=False,
                failed_attempts=0,
                remaining_seconds=0,
            ),
        )

    global_tripped = False
    global_retry_after = 0
    if not was_ip_locked:
        global_tripped, global_retry_after, newly_triggered = (
            ctx.session_store.record_global_unlock_failure(now=ctx.now)
        )
        if newly_triggered:
            notify_global_unlock_throttle(
                failed_attempts=ctx.session_store.global_unlock_max_failures,
                window_seconds=ctx.session_store.global_unlock_window_seconds,
                retry_after_seconds=global_retry_after,
                now=ctx.now,
                config=ctx.notify_config,
                opener=ctx.notify_opener,
            )

    effective_locked = result.lockout.is_locked or global_tripped
    effective_retry = max(result.lockout.remaining_seconds, global_retry_after)
    lockout_dto = LockoutStatusDTO(
        is_locked=effective_locked,
        failed_attempts=result.lockout.failed_attempts,
        remaining_seconds=effective_retry if effective_locked else 0,
    )
    failure_message = (
        f"Too many failed attempts across this service. Try again in {effective_retry}s."
        if global_tripped and not result.lockout.is_locked
        else result.message
    )
    failed_body = OwnerUnlockResponseDTO(
        success=False,
        message=failure_message,
        is_demo_mode=ctx.public_demo_enabled and not ctx.is_owner_unlocked,
        is_test_mode=False,
        lockout=lockout_dto,
    )
    if effective_locked:
        retry_after = str(max(1, effective_retry))
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=failed_body.model_dump(),
            headers={"Retry-After": retry_after},
        )
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content=failed_body.model_dump(),
    )


@router.post("/auth/lock", response_model=OwnerLockResponseDTO)
def post_auth_lock(
    response: Response,
    ctx: AuthRequestContext = Depends(get_auth_request_context),
) -> OwnerLockResponseDTO:
    """Clear owner and environment cookies, flush caches, and re-lock or return to Demo Mode."""

    def _clear_cookies() -> None:
        clear_owner_cookie(response, secure=ctx.is_https)
        clear_env_mode_cookie(response, secure=ctx.is_https)

    handle_owner_lock({}, on_cookie_clear=_clear_cookies)

    if ctx.require_owner_auth:
        message = "Live Mode locked. Passphrase required to unlock."
    elif ctx.public_demo_enabled:
        message = "Live Mode locked. Returned to Portfolio Demo Mode."
    else:
        message = "Owner cookies cleared (Public Demo Mode is disabled on this server)."

    return OwnerLockResponseDTO(
        success=True,
        message=message,
        public_demo_enabled=ctx.public_demo_enabled,
        require_owner_auth=ctx.require_owner_auth,
        is_locked=ctx.require_owner_auth,
        is_demo_mode=ctx.public_demo_enabled,
        is_test_mode=False,
    )
