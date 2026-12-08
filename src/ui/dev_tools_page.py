"""Extensible Dev Tools hub housing Environment/Test controls and Backup & Import/Export."""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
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
from src.database.env import (
    LIVE_DB_PATH,
    TEST_DB_PATH,
    get_environment_label,
    is_database_empty,
    resolve_db_path,
)
from src.ui.transfer_page import render_transfer_page
from src.utils.seeder import seed_test_database

TEST_MODE_STATE_KEY = "is_test_mode"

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
    """Remove transient UI/import keys so no state bleeds across Live and Test modes.

    Preserves ``is_test_mode`` and any unrelated application state.
    Returns the sorted list of removed keys (useful for headless testing).
    """
    keys_to_remove = sorted(
        key
        for key in list(session_state.keys())
        if key != TEST_MODE_STATE_KEY
        and (key in _TRANSIENT_EXACT_KEYS or key.startswith(_TRANSIENT_PREFIXES))
    )
    for key in keys_to_remove:
        del session_state[key]
    return keys_to_remove


def format_storage_status(
    db_path: Path | str,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> str:
    """Return a safe, human-readable storage backend label (never includes secrets)."""
    storage = describe_storage_target(
        db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    return f"{storage.label} ({storage.target})"


def _render_environment_section(db_path: Path, is_test_mode: bool) -> None:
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

    if not is_test_mode:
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


def _render_transfer_section(db_path: Path, is_test_mode: bool) -> None:
    render_transfer_page(db_path=db_path, is_test_mode=is_test_mode, show_title=False)


# Modular registry: append new (tab_label, render_callable) entries here as Dev Tools grows.
DEV_TOOLS_SECTIONS: list[tuple[str, Callable[[Path, bool], None]]] = [
    ("Environment & Test Data", _render_environment_section),
    ("Backup & Import/Export", _render_transfer_section),
]


def render_dev_tools_page(
    db_path: Path | str | None = None,
    is_test_mode: bool = False,
) -> None:
    active_db_path = Path(db_path) if db_path is not None else resolve_db_path(is_test_mode)
    env_label = get_environment_label(is_test_mode)
    storage_status = format_storage_status(active_db_path)

    st.title("Dev Tools")
    st.caption(
        f"Active environment: **{env_label}** (`{storage_status}`). "
        "Manage Test/Live databases, demo data, and JSON backups."
    )

    tabs = st.tabs([label for label, _ in DEV_TOOLS_SECTIONS])
    for tab, (_, render_fn) in zip(tabs, DEV_TOOLS_SECTIONS):
        with tab:
            render_fn(active_db_path, is_test_mode)