from __future__ import annotations

import streamlit as st

from src.database.db import init_db
from src.ui.analytics_tab import render_analytics_tab
from src.ui.log_tab import render_log_tab
import src.ui.pwa_helper as pwa_helper
from src.ui.sessions_tab import render_sessions_tab
from src.ui.transfer_page import render_transfer_page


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


def _render_pwa_banner() -> None:
    """Call the online/offline banner helper in src.ui.pwa_helper regardless of exact name."""
    for fn_name in (
        "render_connection_banner",
        "render_offline_banner",
        "render_status_banner",
        "render_network_banner",
        "show_connection_status",
    ):
        fn = getattr(pwa_helper, fn_name, None)
        if callable(fn):
            fn()
            return


def render_tracker_home() -> None:
    _render_pwa_banner()
    tab_log, tab_sessions, tab_explore = st.tabs(["Log", "Sessions", "Explore"])
    with tab_log:
        render_log_tab()
    with tab_sessions:
        render_sessions_tab()
    with tab_explore:
        render_analytics_tab()


def render_backup_transfer() -> None:
    _render_pwa_banner()
    render_transfer_page()


def main() -> None:
    st.set_page_config(
        page_title="Dad Fishing PWA",
        page_icon="🎣",
        layout="centered",
        initial_sidebar_state="expanded",
    )
    init_db()
    if hasattr(pwa_helper, "inject_pwa_head"):
        pwa_helper.inject_pwa_head()
    _apply_outdoor_mobile_styles()

    pages = [
        st.Page(render_tracker_home, title="Fishing Tracker", icon="🎣", default=True),
        st.Page(render_backup_transfer, title="Backup & Import/Export", icon="💾"),
    ]
    nav = st.navigation(pages, position="top")
    nav.run()


if __name__ == "__main__":
    main()