"""Pure headless app-mode routing, environment status, owner auth, and cache-safe reset service.

Zero Streamlit or src.ui imports — shared by the Streamlit compatibility UI and future FastAPI routers.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.database.config import DEFAULT_ENV_FILE
from src.database.connection import describe_storage_target
from src.database.demo_sandbox import provision_demo_sandbox, release_demo_sandbox
from src.database.env import DEMO_SESSIONS_DIR, LIVE_DB_PATH, resolve_db_path
from src.services.analytics_service import NLQ_TRANSIENT_STATE_KEYS
from src.utils.auth import (
    AuthConfig,
    UnlockResult,
    attempt_owner_unlock,
    get_lockout_status,
    load_auth_config,
    verify_owner_token,
)
from src.utils.media import LOCAL_MEDIA_DIR, describe_media_storage
from src.utils.nlq import clear_nlq_cache, describe_nlq_status, load_gemini_config
from src.utils.notifications import (
    NotificationConfig,
    UrlOpener,
    notify_owner_lockout_triggered,
    notify_owner_login_success,
)
from src.utils.weather import clear_weather_cache

TEST_MODE_STATE_KEY = "is_test_mode"
OWNER_UNLOCKED_STATE_KEY = "is_owner_unlocked"

OFFLINE_SYNC_REPORT_KEY = "offline_sync_last_report"
OFFLINE_PENDING_CLEAR_IDS_KEY = "offline_pending_clear_event_ids"
OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY = "offline_sync_last_payload_sig"
OFFLINE_SYNC_NONCE_KEY = "offline_sync_probe_nonce"
OFFLINE_LAST_MIRRORED_CONTEXT_KEY = "offline_last_mirrored_context_json"

OFFLINE_BRIDGE_TRANSIENT_KEYS: tuple[str, ...] = (
    OFFLINE_SYNC_REPORT_KEY,
    OFFLINE_PENDING_CLEAR_IDS_KEY,
    OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY,
    OFFLINE_LAST_MIRRORED_CONTEXT_KEY,
)

_DEMO_STORAGE_LABEL = "Isolated Demo Sandbox (Ephemeral SQLite)"

_TRANSIENT_EXACT_KEYS = frozenset(
    {
        "pending_catch_mismatch",
        "v2_json_uploader",
        "transfer_loaded_sig",
        "transfer_working_payload",
        "transfer_pre_import_backup_downloaded",
        "transfer_skip_pre_import_backup",
        "confirm_replace_all_checkbox",
        *OFFLINE_BRIDGE_TRANSIENT_KEYS,
        *NLQ_TRANSIENT_STATE_KEYS,
    }
)
_TRANSIENT_PREFIXES = (
    "anom_",
    "flag_match_",
    "transfer_",
    "log_edit_",
    "log_confirm_del_",
    "log_catch_mismatch_",
    "editing_",
    "confirm_del_",
    "catch_stint_mismatch_",
)


@dataclass(frozen=True)
class AppModeContext:
    """Resolved runtime mode and database target for the current session."""

    public_demo_enabled: bool
    is_demo_mode: bool
    is_test_mode: bool
    active_db_path: Path
    auth_config: AuthConfig


def resolve_app_mode(
    session_state: MutableMapping[str, Any],
    *,
    auth_config: AuthConfig | None = None,
    cookie_token: str | None = None,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    live_db_path: Path | str = LIVE_DB_PATH,
    session_count: int | None = None,
    rng_seed: int | None = None,
    now: datetime | None = None,
) -> AppModeContext:
    """Pure, headless mode router deciding between Live, Test, and per-visitor Demo Mode."""
    cfg = auth_config if auth_config is not None else load_auth_config()

    if not cfg.public_demo_enabled:
        is_test_mode = bool(session_state.setdefault(TEST_MODE_STATE_KEY, False))
        active_db_path = resolve_db_path(is_test_mode)
        return AppModeContext(
            public_demo_enabled=False,
            is_demo_mode=False,
            is_test_mode=is_test_mode,
            active_db_path=active_db_path,
            auth_config=cfg,
        )

    # Public Demo Mode enabled: fail-safe into Demo if LIVE_ACCESS_PIN_HASH is unset/invalid.
    if not cfg.owner_unlock_configured:
        session_state[OWNER_UNLOCKED_STATE_KEY] = False
        is_unlocked = False
    elif OWNER_UNLOCKED_STATE_KEY not in session_state:
        # Fresh browser session/reload: verify signed cookie synchronously for zero Demo flash.
        is_unlocked = verify_owner_token(cookie_token, cfg.pin_hash, now=now)
        session_state[OWNER_UNLOCKED_STATE_KEY] = is_unlocked
    else:
        # Respect explicit in-session unlock/lock transitions (avoids stale-cookie re-unlock).
        is_unlocked = bool(session_state[OWNER_UNLOCKED_STATE_KEY])

    if not is_unlocked:
        session_state[TEST_MODE_STATE_KEY] = False
        demo_db_path = provision_demo_sandbox(
            session_state,
            demo_dir=demo_dir,
            live_db_path=live_db_path,
            session_count=session_count,
            rng_seed=rng_seed,
            now=now,
        )
        return AppModeContext(
            public_demo_enabled=True,
            is_demo_mode=True,
            is_test_mode=False,
            active_db_path=demo_db_path,
            auth_config=cfg,
        )

    is_test_mode = bool(session_state.setdefault(TEST_MODE_STATE_KEY, False))
    active_db_path = resolve_db_path(is_test_mode)
    return AppModeContext(
        public_demo_enabled=True,
        is_demo_mode=False,
        is_test_mode=is_test_mode,
        active_db_path=active_db_path,
        auth_config=cfg,
    )


def clear_environment_transient_state(
    session_state: MutableMapping[str, Any],
    *,
    clear_caches: bool = True,
) -> list[str]:
    """Remove transient UI/import/inline-edit keys so no state bleeds across modes.

    Preserves ``is_test_mode``, ``is_owner_unlocked``, display-unit preferences, Demo NLQ
    quota counts, and any unrelated application state. When ``clear_caches`` is True
    (default), also flushes process-level NLQ and weather TTL caches.
    """
    keys_to_remove = sorted(
        key
        for key in list(session_state.keys())
        if key not in (TEST_MODE_STATE_KEY, OWNER_UNLOCKED_STATE_KEY)
        and (key in _TRANSIENT_EXACT_KEYS or key.startswith(_TRANSIENT_PREFIXES))
    )
    for key in keys_to_remove:
        del session_state[key]

    if clear_caches:
        clear_nlq_cache()
        clear_weather_cache()

    return keys_to_remove


def can_switch_environment(is_demo_mode: bool) -> bool:
    """Return False in Public Demo Mode so unauthenticated visitors cannot switch to Live Mode."""
    return not is_demo_mode


def can_mutate_sandbox_data(is_test_mode: bool, is_demo_mode: bool = False) -> bool:
    """Return True only in Test or Demo mode; destructive seed/clear actions stay locked out of Live."""
    return bool(is_test_mode or is_demo_mode)


def format_storage_status(
    db_path: Path | str,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    is_demo_mode: bool = False,
) -> str:
    """Return a safe, human-readable storage backend label (never exposes secrets or live hosts in Demo)."""
    if is_demo_mode:
        return _DEMO_STORAGE_LABEL

    storage = describe_storage_target(
        db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    return f"{storage.label} ({storage.target})"


def format_media_storage_status(
    db_path: Path | str,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    is_demo_mode: bool = False,
) -> str:
    """Return a safe, human-readable media storage label (never exposes secrets or R2 in Demo)."""
    status = describe_media_storage(
        db_path,
        live_db_path=live_db_path,
        demo_dir=demo_dir,
        local_media_dir=local_media_dir,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
        is_demo_mode=is_demo_mode,
    )
    return f"{status.label} ({status.target})"


def format_nlq_status(
    *,
    is_demo_mode: bool = False,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> str:
    """Return a secret-free Gemini NLQ status label (masking internal details in Demo)."""
    config = load_gemini_config(
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    return describe_nlq_status(is_demo_mode=is_demo_mode, config=config)


def handle_owner_unlock_submit(
    candidate: str,
    stored_hash: str | None,
    session_state: MutableMapping[str, Any],
    *,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    now: datetime | None = None,
    notify_config: NotificationConfig | None = None,
    notify_opener: UrlOpener | None = None,
    on_cookie_set: Callable[[str], None] | None = None,
) -> UnlockResult:
    """Verify an owner passphrase submission, transition to Live Mode, and send security alerts."""
    was_locked = get_lockout_status(session_state, now=now).is_locked
    result = attempt_owner_unlock(
        candidate,
        stored_hash,
        session_state,
        now=now,
    )
    if result.success and result.token:
        session_state[OWNER_UNLOCKED_STATE_KEY] = True
        session_state[TEST_MODE_STATE_KEY] = False
        release_demo_sandbox(session_state, demo_dir=demo_dir)
        clear_environment_transient_state(session_state)
        if on_cookie_set is not None:
            on_cookie_set(result.token)
        notify_owner_login_success(
            now=now,
            config=notify_config,
            opener=notify_opener,
        )
    elif not was_locked and result.lockout.is_locked:
        notify_owner_lockout_triggered(
            failed_attempts=result.lockout.failed_attempts,
            lockout_seconds=result.lockout.remaining_seconds,
            now=now,
            config=notify_config,
            opener=notify_opener,
        )
    return result


def handle_owner_lock(
    session_state: MutableMapping[str, Any],
    *,
    on_cookie_clear: Callable[[], None] | None = None,
) -> None:
    """Lock Live Mode, clear transient state/caches, and return the session to Demo Mode."""
    session_state[OWNER_UNLOCKED_STATE_KEY] = False
    session_state[TEST_MODE_STATE_KEY] = False
    clear_environment_transient_state(session_state)
    if on_cookie_clear is not None:
        on_cookie_clear()
