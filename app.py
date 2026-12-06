from __future__ import annotations

import streamlit as st

from src.database.db import init_db
from src.database.env import resolve_db_path
from src.ui.analytics_tab import render_analytics_tab
from src.ui.dev_tools_page import TEST_MODE_STATE_KEY, render_dev_tools_page
from src.ui.formatting import (
    PRIMARY_UNIT_STATE_KEY,
    VALID_WEIGHT_UNITS,
    get_primary_weight_unit,
    normalize_weight_unit,
)
from src.ui.log_tab import render_log_tab
from src.ui.pwa_helper import inject_pwa_head, render_connection_banner
from src.ui.sessions_tab import render_sessions_tab

_DISPLAY_UNIT_WIDGET_KEY = "display_unit_selector_widget"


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


def _get_active_environment() -> tuple[bool, object]:
    """Return `(is_test_mode, active_db_path)` with Live mode as the startup default."""
    is_test_mode = bool(st.session_state.setdefault(TEST_MODE_STATE_KEY, False))
    active_db_path = resolve_db_path(is_test_mode)
    return is_test_mode, active_db_path


def _render_test_mode_banner(is_test_mode: bool) -> None:
    """Render a persistent, high-contrast warning banner whenever Test mode is active."""
    if is_test_mode:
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
    is_test_mode, active_db_path = _get_active_environment()
    render_connection_banner()
    _render_test_mode_banner(is_test_mode)
    primary_unit = _render_display_unit_selector()

    tab_log, tab_sessions, tab_explore = st.tabs(["Log", "Sessions", "Explore"])
    with tab_log:
        render_log_tab(primary_unit=primary_unit, db_path=active_db_path)
    with tab_sessions:
        render_sessions_tab(primary_unit=primary_unit, db_path=active_db_path)
    with tab_explore:
        render_analytics_tab(primary_unit=primary_unit, db_path=active_db_path)


def render_dev_tools() -> None:
    is_test_mode, active_db_path = _get_active_environment()
    render_connection_banner()
    _render_test_mode_banner(is_test_mode)
    render_dev_tools_page(db_path=active_db_path, is_test_mode=is_test_mode)


def main() -> None:
    st.set_page_config(
        page_title="Dad Fishing PWA",
        page_icon="🎣",
        layout="centered",
        initial_sidebar_state="expanded",
    )
    _, active_db_path = _get_active_environment()
    init_db(active_db_path)
    inject_pwa_head()
    _apply_outdoor_mobile_styles()

    pages = [
        st.Page(render_tracker_home, title="Fishing Tracker", icon="🎣", default=True),
        st.Page(render_dev_tools, title="Dev Tools", icon="🛠️"),
    ]
    nav = st.navigation(pages, position="top")
    nav.run()


if __name__ == "__main__":
    main()