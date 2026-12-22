"""Bootstrap and stateless HTTP Owner Auth endpoints (``/api/bootstrap``, ``/api/auth/*``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.api.dependencies import (
    AuthRequestContext,
    RequestContext,
    clear_demo_cookie,
    clear_env_mode_cookie,
    clear_owner_cookie,
    get_auth_request_context,
    get_request_context,
    set_owner_cookie,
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
    ctx: RequestContext = Depends(get_request_context),
) -> BootstrapResponseDTO:
    """Return mode flags, secret-free status, active session, tackle options, and Demo NLQ quota."""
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
    """Verify owner passphrase, enforce IP lockout, release Demo sandbox, and set HttpOnly cookie."""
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

    def _apply_owner_cookies(token: str) -> None:
        set_owner_cookie(response, token, secure=ctx.is_https)
        clear_demo_cookie(response, secure=ctx.is_https)
        clear_env_mode_cookie(response, secure=ctx.is_https)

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

    lockout_dto = LockoutStatusDTO(
        is_locked=result.lockout.is_locked,
        failed_attempts=result.lockout.failed_attempts,
        remaining_seconds=result.lockout.remaining_seconds,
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
            lockout=lockout_dto,
        )

    failed_body = OwnerUnlockResponseDTO(
        success=False,
        message=result.message,
        is_demo_mode=ctx.public_demo_enabled and not ctx.is_owner_unlocked,
        is_test_mode=False,
        lockout=lockout_dto,
    )
    if result.lockout.is_locked:
        retry_after = str(max(1, result.lockout.remaining_seconds))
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
    """Clear owner and environment cookies, flush caches, and return to Demo Mode when enabled."""

    def _clear_cookies() -> None:
        clear_owner_cookie(response, secure=ctx.is_https)
        clear_env_mode_cookie(response, secure=ctx.is_https)

    handle_owner_lock({}, on_cookie_clear=_clear_cookies)

    if ctx.public_demo_enabled:
        message = "Live Mode locked. Returned to Portfolio Demo Mode."
    else:
        message = "Owner cookies cleared (Public Demo Mode is disabled on this server)."

    return OwnerLockResponseDTO(
        success=True,
        message=message,
        public_demo_enabled=ctx.public_demo_enabled,
        is_demo_mode=ctx.public_demo_enabled,
        is_test_mode=False,
    )
