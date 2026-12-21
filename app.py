from __future__ import annotations

import streamlit as st

from src.database.db import init_db
from src.services.app_service import (
    OWNER_UNLOCKED_STATE_KEY,
    TEST_MODE_STATE_KEY,
    AppModeContext,
    resolve_app_mode,
)
from src.ui.analytics_tab import render_analytics_tab
from src.ui.auth_cookie import flush_pending_owner_cookie, get_owner_cookie_token
from src.ui.conditions_tab import render_conditions_tab
from src.ui.dev_tools_page import render_dev_tools_page
from src.ui.formatting import (
    PRIMARY_UNIT_STATE_KEY,
    VALID_WEIGHT_UNITS,
    get_primary_weight_unit,
    normalize_weight_unit,
)
from src.ui.log_tab import render_log_tab
from src.ui.offline_bridge import (
    mirror_offline_context,
    render_offline_sync_banner,
    run_offline_auto_sync,
)
from src.ui.pwa_helper import inject_pwa_head, render_connection_banner
from src.ui.sessions_tab import render_sessions_tab
from src.utils.auth import load_auth_config

_DISPLAY_UNIT_WIDGET_KEY = "display_unit_selector_widget"

__all__ = [
    "AppModeContext",
    "OWNER_UNLOCKED_STATE_KEY",
    "TEST_MODE_STATE_KEY",
    "main",
    "render_dev_tools",
    "render_tracker_home",
    "resolve_app_mode",
]


def _apply_outdoor_mobile_styles() -> None:
    st.markdown(
        """
        <style>
        .stButton > button {
            min-height: 3.1rem;
            font-weight: 600;
            border-radius: 0.65rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _get_active_mode() -> AppModeContext:
    """Resolve the active runtime mode using current session state and request cookies."""
    auth_config = load_auth_config()
    cookie_token = get_owner_cookie_token() if auth_config.public_demo_enabled else None
    return resolve_app_mode(
        st.session_state,
        auth_config=auth_config,
        cookie_token=cookie_token,
    )


def _render_demo_mode_banner(is_demo_mode: bool) -> None:
    """Render a clean, non-intrusive Portfolio Demo banner for unauthenticated visitors."""
    if is_demo_mode:
        st.info(
            "**Portfolio Demo Mode** — You're exploring a private, auto-seeded sandbox of the "
            "Dad Fishing PWA. Try starting a session, logging a catch, switching swims, or "
            "filtering stats in **Explore** — nothing you do affects other visitors or live data.",
            icon="🎣",
        )


def _render_test_mode_banner(is_test_mode: bool, is_demo_mode: bool = False) -> None:
    """Render a persistent, high-contrast warning banner whenever Test mode is active."""
    if is_test_mode and not is_demo_mode:
        st.warning(
            "**TEST MODE ACTIVE** — You are using the isolated Test database (`data/fishing_test.db`). "
            "Changes here will not affect your Live database. Switch back in **Dev Tools**.",
            icon="🧪",
        )


def _render_display_unit_selector() -> str:
    """Render a compact session-persisted lb/oz vs. kg display unit selector."""
    current_unit = get_primary_weight_unit(st.session_state)
    selected = st.segmented_control(
        "Display Units",
        options=list(VALID_WEIGHT_UNITS),
        default=current_unit,
        format_func=lambda u: "UK lb / oz" if u == "lb" else "Kilograms (kg)",
        key=_DISPLAY_UNIT_WIDGET_KEY,
    )
    resolved = normalize_weight_unit(selected or current_unit)
    st.session_state[PRIMARY_UNIT_STATE_KEY] = resolved
    return resolved


def render_tracker_home() -> None:
    mode = _get_active_mode()
    render_connection_banner(allow_offline_notebook=not mode.is_demo_mode)
    _render_demo_mode_banner(mode.is_demo_mode)
    _render_test_mode_banner(mode.is_test_mode, is_demo_mode=mode.is_demo_mode)
    if not mode.is_demo_mode:
        render_offline_sync_banner()
    primary_unit = _render_display_unit_selector()

    tab_log, tab_sessions, tab_explore, tab_conditions = st.tabs(
        ["Log", "Sessions", "Explore", "Conditions"]
    )
    with tab_log:
        render_log_tab(primary_unit=primary_unit, db_path=mode.active_db_path)
    with tab_sessions:
        render_sessions_tab(primary_unit=primary_unit, db_path=mode.active_db_path)
    with tab_explore:
        render_analytics_tab(
            primary_unit=primary_unit,
            db_path=mode.active_db_path,
            is_demo_mode=mode.is_demo_mode,
        )
    with tab_conditions:
        render_conditions_tab(db_path=mode.active_db_path)

    mirror_offline_context(
        db_path=mode.active_db_path,
        primary_unit=primary_unit,
        is_demo_mode=mode.is_demo_mode,
    )


def render_dev_tools() -> None:
    mode = _get_active_mode()
    render_connection_banner(allow_offline_notebook=not mode.is_demo_mode)
    _render_demo_mode_banner(mode.is_demo_mode)
    _render_test_mode_banner(mode.is_test_mode, is_demo_mode=mode.is_demo_mode)
    if not mode.is_demo_mode:
        render_offline_sync_banner()
    render_dev_tools_page(
        db_path=mode.active_db_path,
        is_test_mode=mode.is_test_mode,
        is_demo_mode=mode.is_demo_mode,
        public_demo_enabled=mode.public_demo_enabled,
        auth_config=mode.auth_config,
    )


def main() -> None:
    st.set_page_config(
        page_title="Dad Fishing PWA",
        page_icon="🎣",
        layout="centered",
        initial_sidebar_state="expanded",
    )
    mode = _get_active_mode()
    init_db(mode.active_db_path)
    inject_pwa_head(enable_service_worker=not mode.is_demo_mode)
    flush_pending_owner_cookie()
    run_offline_auto_sync(
        db_path=mode.active_db_path,
        is_demo_mode=mode.is_demo_mode,
    )
    _apply_outdoor_mobile_styles()

    pages = [
        st.Page(render_tracker_home, title="Fishing Tracker", icon="🎣", default=True),
        st.Page(render_dev_tools, title="Dev Tools", icon="🛠️"),
    ]
    nav = st.navigation(pages, position="top")
    nav.run()


if __name__ == "__main__":
    main()