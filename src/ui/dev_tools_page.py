"""Extensible Dev Tools hub housing Environment/Test controls, Backup/Transfer, and Owner Access."""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from src.database.config import DEFAULT_ENV_FILE
from src.database.connection import describe_storage_target
from src.database.db import (
    clear_test_database,
    get_all_sessions,
    init_db,
    query_catches,
)
from src.database.demo_sandbox import (
    clear_demo_sandbox,
    release_demo_sandbox,
    reset_demo_sandbox,
)
from src.database.env import (
    DEMO_SESSIONS_DIR,
    LIVE_DB_PATH,
    TEST_DB_PATH,
    get_environment_label,
    is_database_empty,
    resolve_db_path,
)
from src.ui.auth_cookie import queue_clear_owner_cookie, queue_set_owner_cookie
from src.ui.transfer_page import render_transfer_page
from src.utils.auth import (
    AuthConfig,
    UnlockResult,
    attempt_owner_unlock,
    get_lockout_status,
    load_auth_config,
)
from src.utils.notifications import (
    NotificationConfig,
    UrlOpener,
    notify_owner_lockout_triggered,
    notify_owner_login_success,
)
from src.utils.seeder import seed_test_database

TEST_MODE_STATE_KEY = "is_test_mode"
OWNER_UNLOCKED_STATE_KEY = "is_owner_unlocked"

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
    }
)
_TRANSIENT_PREFIXES = ("anom_", "flag_match_", "transfer_")


def clear_environment_transient_state(session_state: MutableMapping[str, Any]) -> list[str]:
    """Remove transient UI/import keys so no state bleeds across Live, Test, and Demo modes.

    Preserves ``is_test_mode``, ``is_owner_unlocked``, and any unrelated application state.
    Returns the sorted list of removed keys (useful for headless testing).
    """
    keys_to_remove = sorted(
        key
        for key in list(session_state.keys())
        if key not in (TEST_MODE_STATE_KEY, OWNER_UNLOCKED_STATE_KEY)
        and (key in _TRANSIENT_EXACT_KEYS or key.startswith(_TRANSIENT_PREFIXES))
    )
    for key in keys_to_remove:
        del session_state[key]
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


def handle_owner_unlock_submit(
    candidate: str,
    stored_hash: str | None,
    session_state: MutableMapping[str, Any],
    *,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    now: datetime | None = None,
    notify_config: NotificationConfig | None = None,
    notify_opener: UrlOpener | None = None,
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
        queue_set_owner_cookie(session_state, result.token)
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


def handle_owner_lock(session_state: MutableMapping[str, Any]) -> None:
    """Lock Live Mode, queue browser cookie removal, and return the session to Demo Mode."""
    session_state[OWNER_UNLOCKED_STATE_KEY] = False
    session_state[TEST_MODE_STATE_KEY] = False
    clear_environment_transient_state(session_state)
    queue_clear_owner_cookie(session_state)


def _render_demo_environment_section(db_path: Path) -> None:
    storage_status = format_storage_status(db_path, is_demo_mode=True)

    st.subheader("Database Environment")
    st.caption(
        "Live/Test database switching is visible here as part of the engineering showcase "
        "and is locked in Public Demo Mode."
    )

    st.radio(
        "Active Environment",
        options=["Live (Production)", "Test (Isolated Demo Sandbox)"],
        index=1,
        horizontal=True,
        disabled=True,
        key="dev_tools_env_radio_demo_locked",
    )
    st.info(
        "**Portfolio Demo Mode:** You are exploring your own private, auto-seeded sandbox. "
        "Changes here never affect other visitors or production data.",
        icon="🔒",
    )
    st.markdown(f"**Current Mode:** `Demo`  |  **Storage Backend:** `{storage_status}`")

    st.divider()
    st.subheader("Demo Sandbox Controls")

    init_db(db_path)
    demo_empty = is_database_empty(db_path)

    if demo_empty:
        st.caption("Demo sandbox status: **Empty** (0 sessions, 0 catches).")
    else:
        sessions = get_all_sessions(db_path=db_path)
        catches = query_catches(db_path=db_path)
        col1, col2 = st.columns(2)
        col1.metric("Demo Sessions", len(sessions))
        col2.metric("Demo Catches", len(catches))

    seed_col, clear_col = st.columns(2)

    with seed_col:
        if st.button(
            "Seed New Demo Data",
            type="primary",
            use_container_width=True,
            key="dev_tools_seed_demo_db_btn",
            help="Replaces your Demo sandbox with freshly randomised historical sessions.",
        ):
            report = reset_demo_sandbox(db_path=db_path, live_db_path=LIVE_DB_PATH)
            clear_environment_transient_state(st.session_state)
            st.session_state["dev_tools_last_notice"] = (
                f"Seeded Demo sandbox with {report.sessions_inserted} randomised sessions "
                f"and {report.catches_inserted} catches."
            )
            st.rerun()

    with clear_col:
        if st.button(
            "Clear / Reset Demo Data",
            use_container_width=True,
            disabled=demo_empty,
            key="dev_tools_clear_demo_db_btn",
            help="Clears all sessions, swim stints, and catches from your Demo sandbox.",
        ):
            clear_demo_sandbox(db_path=db_path, live_db_path=LIVE_DB_PATH)
            clear_environment_transient_state(st.session_state)
            st.session_state["dev_tools_last_notice"] = "Demo sandbox cleared."
            st.rerun()

    notice = st.session_state.pop("dev_tools_last_notice", None)
    if notice:
        st.success(notice)


def _render_environment_section(
    db_path: Path,
    is_test_mode: bool,
    is_demo_mode: bool = False,
) -> None:
    if is_demo_mode:
        _render_demo_environment_section(db_path)
        return

    env_label = get_environment_label(is_test_mode)
    storage_status = format_storage_status(db_path)

    st.subheader("Database Environment")
    st.caption(
        "Switch between your real Live database and an isolated Test database for demos "
        "or trying out inputs. The app always opens in Live mode by default."
    )

    mode_options = ["Live (Production)", "Test (Isolated Demo Sandbox)"]
    current_index = 1 if is_test_mode else 0
    selected_mode = st.radio(
        "Active Environment",
        options=mode_options,
        index=current_index,
        horizontal=True,
        key="dev_tools_env_radio",
    )
    desired_test_mode = selected_mode.startswith("Test")

    if desired_test_mode != is_test_mode:
        st.session_state[TEST_MODE_STATE_KEY] = desired_test_mode
        clear_environment_transient_state(st.session_state)
        init_db(resolve_db_path(desired_test_mode))
        st.rerun()

    st.markdown(f"**Current Mode:** `{env_label}`  |  **Storage Backend:** `{storage_status}`")

    st.divider()
    st.subheader("Test Data Controls")

    if not can_mutate_sandbox_data(is_test_mode, is_demo_mode=False):
        st.info(
            "You are currently in **Live** mode. Switch to **Test** mode above to seed "
            "randomised demo data or clear the Test database."
        )
        return

    init_db(TEST_DB_PATH)
    test_empty = is_database_empty(TEST_DB_PATH)

    if test_empty:
        st.caption("Test database status: **Empty** (0 sessions, 0 catches).")
    else:
        sessions = get_all_sessions(db_path=TEST_DB_PATH)
        catches = query_catches(db_path=TEST_DB_PATH)
        col1, col2 = st.columns(2)
        col1.metric("Test Sessions", len(sessions))
        col2.metric("Test Catches", len(catches))

    seed_col, clear_col = st.columns(2)

    with seed_col:
        if st.button(
            "Seed Randomised Demo Data",
            type="primary",
            use_container_width=True,
            key="dev_tools_seed_test_db_btn",
            help="Replaces all Test database rows with freshly randomised historical sessions.",
        ):
            report = seed_test_database(db_path=TEST_DB_PATH, live_db_path=LIVE_DB_PATH)
            clear_environment_transient_state(st.session_state)
            st.session_state["dev_tools_last_notice"] = (
                f"Seeded Test database with {report.sessions_inserted} randomised sessions "
                f"and {report.catches_inserted} catches."
            )
            st.rerun()

    with clear_col:
        if st.button(
            "Clear / Reset Test Data",
            use_container_width=True,
            disabled=test_empty,
            key="dev_tools_clear_test_db_btn",
            help="Deletes all sessions, swim stints, and catches from the Test database.",
        ):
            clear_test_database(db_path=TEST_DB_PATH, live_db_path=LIVE_DB_PATH)
            clear_environment_transient_state(st.session_state)
            st.session_state["dev_tools_last_notice"] = "Test database cleared."
            st.rerun()

    notice = st.session_state.pop("dev_tools_last_notice", None)
    if notice:
        st.success(notice)


def _render_transfer_section(
    db_path: Path,
    is_test_mode: bool,
    is_demo_mode: bool = False,
) -> None:
    render_transfer_page(
        db_path=db_path,
        is_test_mode=is_test_mode,
        show_title=False,
        is_demo_mode=is_demo_mode,
    )


def _render_owner_access_section(
    *,
    is_demo_mode: bool,
    auth_config: AuthConfig,
) -> None:
    st.divider()
    with st.expander("🔒 Owner Access", expanded=False):
        if not is_demo_mode:
            st.caption(
                "Owner Live Mode is unlocked on this browser. Lock below to sign out "
                "and return to the public Demo sandbox."
            )
            if st.button(
                "Lock & Return to Demo Mode",
                key="owner_access_lock_btn",
                use_container_width=True,
            ):
                handle_owner_lock(st.session_state)
                st.rerun()
            return

        if not auth_config.owner_unlock_configured:
            st.caption("Owner Live Mode unlock is not configured on this server.")
            return

        lockout = get_lockout_status(st.session_state)
        if lockout.is_locked:
            st.warning(
                f"Too many failed attempts. Try again in **{lockout.remaining_seconds}s**."
            )

        with st.form("owner_unlock_form", clear_on_submit=True):
            passphrase = st.text_input(
                "Owner Passphrase",
                type="password",
                disabled=lockout.is_locked,
                key="owner_unlock_passphrase_input",
            )
            submitted = st.form_submit_button(
                "Unlock Live Mode",
                type="primary",
                disabled=lockout.is_locked,
                use_container_width=True,
            )

        if submitted:
            result = handle_owner_unlock_submit(
                passphrase,
                auth_config.pin_hash,
                st.session_state,
            )
            if result.success:
                st.rerun()
            else:
                st.error(result.message)


# Modular registry: append new (tab_label, render_callable) entries here as Dev Tools grows.
DEV_TOOLS_SECTIONS: list[tuple[str, Callable[..., None]]] = [
    ("Environment & Test Data", _render_environment_section),
    ("Backup & Import/Export", _render_transfer_section),
]


def render_dev_tools_page(
    db_path: Path | str | None = None,
    is_test_mode: bool = False,
    *,
    is_demo_mode: bool = False,
    public_demo_enabled: bool = False,
    auth_config: AuthConfig | None = None,
) -> None:
    active_db_path = Path(db_path) if db_path is not None else resolve_db_path(is_test_mode)
    env_label = get_environment_label(is_test_mode, is_demo_mode=is_demo_mode)
    storage_status = format_storage_status(active_db_path, is_demo_mode=is_demo_mode)

    st.title("Dev Tools")
    st.caption(
        f"Active environment: **{env_label}** (`{storage_status}`). "
        "Manage Test/Live databases, demo data, and JSON backups."
    )

    tabs = st.tabs([label for label, _ in DEV_TOOLS_SECTIONS])
    for tab, (_, render_fn) in zip(tabs, DEV_TOOLS_SECTIONS):
        with tab:
            render_fn(active_db_path, is_test_mode, is_demo_mode)

    if public_demo_enabled:
        resolved_auth = auth_config if auth_config is not None else load_auth_config()
        _render_owner_access_section(
            is_demo_mode=is_demo_mode,
            auth_config=resolved_auth,
        )