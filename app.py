from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from src.database.db import init_db
from src.database.demo_sandbox import provision_demo_sandbox
from src.database.env import DEMO_SESSIONS_DIR, LIVE_DB_PATH, resolve_db_path
from src.ui.analytics_tab import render_analytics_tab
from src.ui.auth_cookie import flush_pending_owner_cookie, get_owner_cookie_token
from src.ui.conditions_tab import render_conditions_tab
from src.ui.dev_tools_page import (
    OWNER_UNLOCKED_STATE_KEY,
    TEST_MODE_STATE_KEY,
    render_dev_tools_page,
)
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
from src.utils.auth import AuthConfig, load_auth_config, verify_owner_token

_DISPLAY_UNIT_WIDGET_KEY = "display_unit_selector_widget"


@dataclass(frozen=True)
class AppModeContext:
    """Resolved runtime mode and database target for the current browser session."""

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