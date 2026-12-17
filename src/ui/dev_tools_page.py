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
    delete_lake_location,
    get_all_lake_locations,
    get_all_sessions,
    get_catches_missing_environment,
    get_known_lakes,
    init_db,
    query_catches,
    upsert_lake_location,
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
from src.ui.analytics_tab import NLQ_TRANSIENT_STATE_KEYS
from src.ui.auth_cookie import queue_clear_owner_cookie, queue_set_owner_cookie
from src.ui.offline_bridge import (
    OFFLINE_BRIDGE_TRANSIENT_KEYS,
    render_demo_pending_queue_notice,
)
from src.ui.photo_ui import clear_photo_cache
from src.ui.transfer_page import render_transfer_page
from src.utils.auth import (
    AuthConfig,
    UnlockResult,
    attempt_owner_unlock,
    get_lockout_status,
    load_auth_config,
)
from src.utils.media import (
    LOCAL_MEDIA_DIR,
    clear_local_test_media,
    describe_media_storage,
)
from src.utils.nlq import describe_nlq_status, load_gemini_config
from src.utils.notifications import (
    NotificationConfig,
    UrlOpener,
    notify_owner_lockout_triggered,
    notify_owner_login_success,
)
from src.utils.seeder import seed_test_database
from src.utils.weather import (
    BackfillReport,
    backfill_missing_environment,
    lookup_uk_postcode,
    round_privacy_coords,
)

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
        *OFFLINE_BRIDGE_TRANSIENT_KEYS,
        *NLQ_TRANSIENT_STATE_KEYS,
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


def can_run_weather_backfill(is_demo_mode: bool) -> bool:
    """Disable bulk Open-Meteo backfills in Public Demo Mode (demo data is pre-seeded)."""
    return not is_demo_mode


def save_lake_location_from_postcode(
    lake_name: str,
    postcode: str,
    *,
    db_path: Path | str | None = None,
    opener: UrlOpener | None = None,
) -> dict[str, Any]:
    """Resolve a UK outward/full postcode to privacy-rounded coords and save to lake_locations."""
    clean_lake = lake_name.strip()
    if not clean_lake:
        raise ValueError("Please enter a lake name.")
    resolved = lookup_uk_postcode(postcode, opener=opener)
    return upsert_lake_location(
        clean_lake,
        resolved["latitude"],
        resolved["longitude"],
        db_path=db_path,
    )


def save_lake_location_manual(
    lake_name: str,
    latitude: float,
    longitude: float,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Round manual coordinates to ~1.1 km swim-privacy precision and save to lake_locations."""
    clean_lake = lake_name.strip()
    if not clean_lake:
        raise ValueError("Please enter a lake name.")
    lat, lon = round_privacy_coords(latitude, longitude)
    return upsert_lake_location(clean_lake, lat, lon, db_path=db_path)


def format_backfill_summary(report: BackfillReport) -> str:
    """Format a BackfillReport into a concise plain-English summary for the Dev Tools UI."""
    if report.total_candidates == 0:
        return "All catches already have weather and lunar data."

    parts = [
        f"Updated weather for {report.weather_updated} catch(es) "
        f"and moonrise/moonset for {report.moon_updated} catch(es) "
        f"({report.api_calls} API call(s))."
    ]
    if report.failed_weather:
        parts.append(
            f"{report.failed_weather} weather lookup(s) failed or timed out (retry when online)."
        )
    if report.skipped_no_location:
        lakes_str = ", ".join(report.unconfigured_lakes)
        parts.append(
            f"Skipped {report.skipped_no_location} catch(es) with no saved lake coordinates ({lakes_str})."
        )
    return " ".join(parts)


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
    media_status = format_media_storage_status(db_path, is_demo_mode=True)
    nlq_status = format_nlq_status(is_demo_mode=True)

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
    st.markdown(f"**Media Storage:** `{media_status}`")
    st.markdown(f"**AI Explore (NLQ):** `{nlq_status}`")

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
            clear_photo_cache()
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
            clear_photo_cache()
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
    media_status = format_media_storage_status(db_path)
    nlq_status = format_nlq_status(is_demo_mode=False)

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
    st.markdown(f"**Media Storage:** `{media_status}`")
    st.markdown(f"**AI Explore (NLQ):** `{nlq_status}`")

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
            clear_local_test_media()
            clear_photo_cache()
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
            clear_local_test_media()
            clear_photo_cache()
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


def _render_lakes_weather_section(
    db_path: Path,
    is_test_mode: bool,
    is_demo_mode: bool = False,
) -> None:
    init_db(db_path)
    st.subheader("Lake Locations (Swim-Privacy Safe)")
    st.caption(
        "Store one approximate postcode or coordinate pair per lake (rounded to ~1 km — "
        "no swim GPS pins). Used for automatic weather, moonrise/moonset, and the Conditions tab."
    )

    saved_locations = get_all_lake_locations(db_path=db_path)
    saved_keys = {loc["lake"].strip().casefold() for loc in saved_locations}
    known_lakes = get_known_lakes(db_path=db_path)
    unconfigured_lakes = [
        lake for lake in known_lakes if lake.strip().casefold() not in saved_keys
    ]

    if unconfigured_lakes:
        st.info(
            "Lakes without coordinates yet: **" + ", ".join(unconfigured_lakes) + "**.",
            icon="📍",
        )

    if saved_locations:
        for loc in saved_locations:
            lake_label = loc["lake"]
            c_info, c_del = st.columns([5, 1])
            with c_info:
                st.markdown(
                    f"**{lake_label}** — `{loc['latitude']:.2f}, {loc['longitude']:.2f}`"
                )
            with c_del:
                if st.button(
                    "Remove",
                    key=f"dev_tools_del_loc_{lake_label}",
                    use_container_width=True,
                ):
                    delete_lake_location(lake_label, db_path=db_path)
                    st.session_state["dev_tools_weather_notice"] = (
                        f"Removed coordinates for '{lake_label}'."
                    )
                    st.rerun()
    else:
        st.caption("No lake locations configured yet.")

    st.divider()
    st.subheader("Add or Update Lake Location")

    lake_choices = list(dict.fromkeys(unconfigured_lakes + known_lakes + ["+ New Lake..."]))
    selected_lake = st.selectbox(
        "Lake",
        options=lake_choices,
        key="dev_tools_loc_lake_sel",
    )
    target_lake = (
        st.text_input(
            "Lake Name",
            placeholder="e.g. Pit 2",
            key="dev_tools_loc_lake_txt",
        )
        if selected_lake == "+ New Lake..."
        else selected_lake
    )

    input_mode = st.radio(
        "Coordinate Method",
        options=["UK Postcode / Outward Code", "Manual Lat / Lon"],
        horizontal=True,
        key="dev_tools_loc_mode",
    )

    if input_mode == "UK Postcode / Outward Code":
        postcode_val = st.text_input(
            "UK Postcode or Outward Code",
            placeholder="e.g. MK7 or MK7 6AA",
            key="dev_tools_loc_postcode",
        )
        if st.button(
            "Lookup & Save Lake Location",
            type="primary",
            use_container_width=True,
            key="dev_tools_loc_save_postcode_btn",
        ):
            try:
                saved = save_lake_location_from_postcode(
                    target_lake,
                    postcode_val,
                    db_path=db_path,
                )
                st.session_state["dev_tools_weather_notice"] = (
                    f"Saved '{saved['lake']}' at {saved['latitude']:.2f}, {saved['longitude']:.2f}."
                )
                st.rerun()
            except (ValueError, RuntimeError) as err:
                st.error(str(err))
    else:
        c_lat, c_lon = st.columns(2)
        with c_lat:
            lat_val = st.number_input(
                "Approximate Latitude",
                min_value=-90.0,
                max_value=90.0,
                value=52.04,
                step=0.01,
                format="%.2f",
                key="dev_tools_loc_lat",
            )
        with c_lon:
            lon_val = st.number_input(
                "Approximate Longitude",
                min_value=-180.0,
                max_value=180.0,
                value=-0.76,
                step=0.01,
                format="%.2f",
                key="dev_tools_loc_lon",
            )
        if st.button(
            "Save Lake Coordinates",
            type="primary",
            use_container_width=True,
            key="dev_tools_loc_save_manual_btn",
        ):
            try:
                saved = save_lake_location_manual(
                    target_lake,
                    float(lat_val),
                    float(lon_val),
                    db_path=db_path,
                )
                st.session_state["dev_tools_weather_notice"] = (
                    f"Saved '{saved['lake']}' at {saved['latitude']:.2f}, {saved['longitude']:.2f}."
                )
                st.rerun()
            except ValueError as err:
                st.error(str(err))

    st.divider()
    st.subheader("Backfill Missing Weather & Moon")

    missing_catches = get_catches_missing_environment(db_path=db_path)
    st.metric("Catches Missing Weather / Moonrise", len(missing_catches))

    if not can_run_weather_backfill(is_demo_mode):
        st.caption(
            "Bulk weather backfill is disabled in Public Demo Mode (demo catches are pre-seeded, "
            "and newly logged catches fetch live weather automatically)."
        )
        st.button(
            "Backfill Missing Weather & Moon",
            disabled=True,
            use_container_width=True,
            key="dev_tools_backfill_weather_demo_locked",
        )
    else:
        if st.button(
            "Backfill Missing Weather & Moon",
            type="primary",
            disabled=len(missing_catches) == 0,
            use_container_width=True,
            key="dev_tools_backfill_weather_btn",
            help="Fetches historical/recent Open-Meteo weather in batches and calculates moonrise/moonset.",
        ):
            with st.spinner("Backfilling weather and lunar data..."):
                report = backfill_missing_environment(db_path=db_path)
            st.session_state["dev_tools_weather_notice"] = format_backfill_summary(report)
            st.rerun()

    notice = st.session_state.pop("dev_tools_weather_notice", None)
    if notice:
        st.success(notice)


def _render_owner_access_section(
    *,
    is_demo_mode: bool,
    auth_config: AuthConfig,
) -> None:
    st.divider()
    if is_demo_mode:
        render_demo_pending_queue_notice()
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
    ("Lakes & Weather", _render_lakes_weather_section),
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