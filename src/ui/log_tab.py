from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import streamlit as st

from src.database.db import (
    delete_catch,
    delete_session,
    delete_swim_stint,
    end_session,
    find_stint_for_timestamp,
    get_active_session,
    get_known_baits,
    get_known_lakes,
    get_known_rigs,
    get_lake_location,
    get_photo_keys_for_session,
    get_photo_keys_for_stint,
    get_previous_stint,
    get_session_stints,
    get_swims_for_lake,
    log_catch,
    query_catches,
    start_session,
    switch_swim,
    update_catch,
    update_session,
    update_swim_stint,
)
from src.ui.formatting import (
    format_duration,
    format_time_window,
    format_weight,
    grams_to_kg,
    grams_to_lb_oz,
    kg_to_grams,
    lb_oz_to_grams,
)
from src.ui.photo_ui import (
    bump_new_catch_photo_nonce,
    cleanup_deleted_catch_photos,
    render_catch_photo_card,
    render_catch_photo_editor_controls,
    render_new_catch_photo_uploader,
    resolve_photo_for_catch_edit,
    upload_optional_catch_photo,
)
from src.utils.moon import calculate_moon_details, format_moon_label
from src.utils.weather import CatchEnvironment, UrlOpener, enrich_catch_environment

NONE_OPTION = "— None —"
ADD_NEW_OPTION = "+ Add new..."


def _combine_today_time(picked_time: time) -> str:
    """Combine today's date with a selected HH:MM time into an ISO minute string."""
    now = datetime.now()
    combined = datetime.combine(now.date(), picked_time)
    return combined.isoformat(timespec="minutes")


def _combine_date_and_time(picked_date: date, picked_time: time) -> str:
    """Combine a selected date and HH:MM time into a canonical ISO minute string."""
    return _format_iso_minute(datetime.combine(picked_date, picked_time))


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def _format_iso_minute(dt: datetime) -> str:
    return dt.replace(second=0, microsecond=0).isoformat(timespec="minutes")


def build_optional_select_options(
    known_values: list[str],
    current_value: str | None = None,
) -> tuple[list[str], int]:
    """Build dropdown options [None, *known, Add new...] and default selection index."""
    cleaned_map: dict[str, str] = {}
    for raw in known_values:
        cleaned = raw.strip()
        if cleaned and cleaned.casefold() not in cleaned_map:
            cleaned_map[cleaned.casefold()] = cleaned

    current_clean = current_value.strip() if current_value else ""
    if current_clean and current_clean.casefold() not in cleaned_map:
        cleaned_map[current_clean.casefold()] = current_clean

    sorted_values = sorted(cleaned_map.values(), key=str.casefold)
    options = [NONE_OPTION, *sorted_values, ADD_NEW_OPTION]

    if not current_clean:
        return options, 0

    target_key = current_clean.casefold()
    for idx, opt in enumerate(options):
        if opt.casefold() == target_key:
            return options, idx
    return options, 0


def resolve_optional_select_value(choice: str, custom_text: str = "") -> str | None:
    """Resolve an optional selectbox choice (plus custom input) into a clean value or None."""
    if choice == NONE_OPTION:
        return None
    if choice == ADD_NEW_OPTION:
        cleaned = custom_text.strip()
        return cleaned if cleaned else None
    cleaned = choice.strip()
    return cleaned if cleaned else None


def format_bait_rig_caption(bait: str | None, rig: str | None) -> str | None:
    """Build a subtle catch-card caption for saved bait/rig values, or None if both unset."""
    parts: list[str] = []
    if bait and bait.strip():
        parts.append(f"Bait: {bait.strip()}")
    if rig and rig.strip():
        parts.append(f"Rig: {rig.strip()}")
    return " • ".join(parts) if parts else None


def format_weather_caption(catch: dict[str, Any]) -> str | None:
    """Build a compact catch-card weather caption, or None if no weather fields are saved."""
    parts: list[str] = []
    pressure = catch.get("air_pressure_hpa")
    trend = catch.get("pressure_trend")
    if pressure is not None:
        pressure_str = f"{float(pressure):.1f} hPa"
        if trend:
            pressure_str = f"{pressure_str} ({trend})"
        parts.append(pressure_str)

    wind_dir = catch.get("wind_direction")
    wind_speed = catch.get("wind_speed_mph")
    if wind_dir and wind_speed is not None:
        parts.append(f"Wind: {wind_dir} {float(wind_speed):.1f} mph")
    elif wind_speed is not None:
        parts.append(f"Wind: {float(wind_speed):.1f} mph")
    elif wind_dir:
        parts.append(f"Wind: {wind_dir}")

    temp_c = catch.get("temperature_c")
    if temp_c is not None:
        parts.append(f"{float(temp_c):.1f}°C")

    return " • ".join(parts) if parts else None


def resolve_environment_for_new_catch(
    lake_name: str,
    caught_at: str,
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Fetch non-blocking weather + moonrise/moonset kwargs for a newly logged catch."""
    loc = get_lake_location(lake_name, db_path=db_path)
    if loc is None:
        return (
            CatchEnvironment().to_db_kwargs(),
            f"No coordinates saved for '{lake_name}' — add them in Conditions or Dev Tools to auto-fill weather.",
        )

    env = enrich_catch_environment(
        caught_at,
        float(loc["latitude"]),
        float(loc["longitude"]),
        now=now,
        opener=opener,
    )
    notice = (
        None
        if env.weather_fetched
        else "Weather offline or timed out — catch saved! Use Backfill in Dev Tools later."
    )
    return env.to_db_kwargs(), notice


def resolve_environment_for_catch_edit(
    lake_name: str,
    old_caught_at: str,
    new_caught_at: str,
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Recalculate weather + moonrise/moonset only when caught_at changes.

    Returns an empty dict when caught_at is unchanged so update_catch() preserves existing
    automated fields via sentinel defaults. Clears stale weather to None if offline/unconfigured.
    """
    if new_caught_at == old_caught_at:
        return {}, None

    loc = get_lake_location(lake_name, db_path=db_path)
    if loc is None:
        return (
            CatchEnvironment().to_db_kwargs(),
            f"Catch time updated — cleared stale weather (no coordinates saved for '{lake_name}').",
        )

    env = enrich_catch_environment(
        new_caught_at,
        float(loc["latitude"]),
        float(loc["longitude"]),
        now=now,
        opener=opener,
    )
    notice = (
        None
        if env.weather_fetched
        else "Catch time updated offline — cleared stale weather (use Backfill in Dev Tools later)."
    )
    return env.to_db_kwargs(), notice


def _render_optional_tackle_picker(
    label: str,
    known_values: list[str],
    key_prefix: str,
    current_value: str | None = None,
    placeholder: str = "",
) -> str | None:
    """Render an optional autocomplete selectbox with '+ Add new...' text fallback."""
    options, default_idx = build_optional_select_options(known_values, current_value=current_value)
    choice = st.selectbox(
        label,
        options=options,
        index=default_idx,
        key=f"{key_prefix}_sel",
    )
    custom_text = ""
    if choice == ADD_NEW_OPTION:
        custom_text = st.text_input(
            f"New {label}",
            placeholder=placeholder,
            key=f"{key_prefix}_txt",
        )
    return resolve_optional_select_value(choice, custom_text=custom_text)


def _render_active_session_editor(
    active_session: dict,
    stint_count: int,
    catch_count: int,
    db_path: Path | str | None = None,
) -> None:
    session_id = int(active_session["id"])
    start_dt = _parse_iso_dt(active_session["start_time"]) or datetime.now()
    known_lakes = get_known_lakes(db_path=db_path)
    lake_options = list(dict.fromkeys([active_session["lake_name"]] + known_lakes))

    with st.container(border=True):
        st.caption(f"Editing Active Session #{session_id}")
        lake_choice = st.selectbox(
            "Lake",
            options=lake_options + ["+ New Lake..."],
            index=0,
            key=f"log_sess_lake_sel_{session_id}",
        )
        lake_name = (
            st.text_input(
                "Lake Name",
                value=active_session["lake_name"],
                key=f"log_sess_lake_txt_{session_id}",
            )
            if lake_choice == "+ New Lake..."
            else lake_choice
        )

        c1, c2 = st.columns(2)
        with c1:
            start_d = st.date_input("Start Date", value=start_dt.date(), key=f"log_sess_sd_{session_id}")
        with c2:
            start_t = st.time_input(
                "Start Time",
                value=start_dt.time().replace(second=0, microsecond=0),
                key=f"log_sess_st_{session_id}",
            )

        notes_val = st.text_input(
            "Session Notes",
            value=active_session.get("notes") or "",
            key=f"log_sess_notes_{session_id}",
        )
        start_iso = _format_iso_minute(datetime.combine(start_d, start_t))

        b_save, b_del, b_close = st.columns(3)
        with b_save:
            if st.button("Save Session", type="primary", use_container_width=True, key=f"log_sess_save_{session_id}"):
                try:
                    update_session(
                        session_id=session_id,
                        lake_name=lake_name,
                        start_time=start_iso,
                        end_time=None,
                        notes=notes_val,
                        db_path=db_path,
                    )
                    st.session_state.pop(f"log_edit_sess_{session_id}", None)
                    st.session_state.pop(f"log_confirm_del_sess_{session_id}", None)
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))
        with b_del:
            if st.button("Delete...", use_container_width=True, key=f"log_sess_del_btn_{session_id}"):
                st.session_state[f"log_confirm_del_sess_{session_id}"] = True
                st.rerun()
        with b_close:
            if st.button("Close", use_container_width=True, key=f"log_sess_close_{session_id}"):
                st.session_state.pop(f"log_edit_sess_{session_id}", None)
                st.session_state.pop(f"log_confirm_del_sess_{session_id}", None)
                st.rerun()

        if st.session_state.get(f"log_confirm_del_sess_{session_id}"):
            st.warning(
                f"Deleting this active session will also remove **{stint_count}** swim stint(s) and **{catch_count}** catch(es)."
            )
            if st.button("Confirm Delete Session", type="primary", key=f"log_sess_confirm_del_{session_id}"):
                photo_keys = get_photo_keys_for_session(session_id, db_path=db_path)
                delete_session(session_id, db_path=db_path)
                cleanup_deleted_catch_photos(photo_keys, db_path=db_path)
                st.session_state.pop(f"log_edit_sess_{session_id}", None)
                st.session_state.pop(f"log_confirm_del_sess_{session_id}", None)
                st.rerun()


def _render_active_stint_editor(
    stint: dict,
    session_id: int,
    lake_name: str,
    stint_catch_count: int,
    db_path: Path | str | None = None,
) -> None:
    stint_id = int(stint["id"])
    start_dt = _parse_iso_dt(stint["started_at"]) or datetime.now()
    prev_stint = get_previous_stint(session_id, excluding_stint_id=stint_id, db_path=db_path)
    known_swims = get_swims_for_lake(lake_name, db_path=db_path)
    swim_options = list(dict.fromkeys([stint["swim_name"]] + known_swims))

    with st.container(border=True):
        st.caption(f"Editing Active Swim Stint: {stint['swim_name']}")
        swim_choice = st.selectbox(
            "Swim",
            options=swim_options + ["+ New Swim..."],
            index=0,
            key=f"log_stint_swim_sel_{stint_id}",
        )
        swim_name = (
            st.text_input("Swim Name", value=stint["swim_name"], key=f"log_stint_swim_txt_{stint_id}")
            if swim_choice == "+ New Swim..."
            else swim_choice
        )

        c1, c2 = st.columns(2)
        with c1:
            start_d = st.date_input("Stint Start Date", value=start_dt.date(), key=f"log_stint_sd_{stint_id}")
        with c2:
            start_t = st.time_input(
                "Stint Start Time",
                value=start_dt.time().replace(second=0, microsecond=0),
                key=f"log_stint_st_{stint_id}",
            )
        start_iso = _format_iso_minute(datetime.combine(start_d, start_t))

        b_save, b_del, b_close = st.columns(3)
        with b_save:
            if st.button("Save Stint", type="primary", use_container_width=True, key=f"log_stint_save_{stint_id}"):
                try:
                    update_swim_stint(
                        stint_id=stint_id,
                        swim_name=swim_name,
                        started_at=start_iso,
                        ended_at=None,
                        db_path=db_path,
                    )
                    st.session_state.pop(f"log_edit_stint_{stint_id}", None)
                    st.session_state.pop(f"log_confirm_del_stint_{stint_id}", None)
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))
        with b_del:
            if st.button("Delete...", use_container_width=True, key=f"log_stint_del_btn_{stint_id}"):
                st.session_state[f"log_confirm_del_stint_{stint_id}"] = True
                st.rerun()
        with b_close:
            if st.button("Close", use_container_width=True, key=f"log_stint_close_{stint_id}"):
                st.session_state.pop(f"log_edit_stint_{stint_id}", None)
                st.session_state.pop(f"log_confirm_del_stint_{stint_id}", None)
                st.rerun()

        if st.session_state.get(f"log_confirm_del_stint_{stint_id}"):
            if prev_stint:
                st.warning(
                    f"Deleting the active swim stint will return you to the previous stint "
                    f"(**{prev_stint['swim_name']}**) and remove **{stint_catch_count}** catch(es) in this stint."
                )
            else:
                st.warning(
                    f"Deleting the active swim stint will remove **{stint_catch_count}** catch(es) "
                    f"in this stint (no previous stint exists in this session)."
                )
            if st.button("Confirm Delete Stint", type="primary", key=f"log_stint_confirm_del_{stint_id}"):
                photo_keys = get_photo_keys_for_stint(stint_id, db_path=db_path)
                delete_swim_stint(stint_id, db_path=db_path)
                cleanup_deleted_catch_photos(photo_keys, db_path=db_path)
                st.session_state.pop(f"log_edit_stint_{stint_id}", None)
                st.session_state.pop(f"log_confirm_del_stint_{stint_id}", None)
                st.rerun()


def _render_log_catch_editor(
    catch: dict,
    session_id: int,
    swim_options: list[str],
    primary_unit: str = "lb",
    db_path: Path | str | None = None,
) -> None:
    catch_id = int(catch["id"])
    caught_dt = _parse_iso_dt(catch["caught_at"]) or datetime.now()
    stints = get_session_stints(session_id, db_path=db_path)
    stint_by_id = {int(s["id"]): s for s in stints}

    mismatch_key = f"log_catch_mismatch_{catch_id}"
    pending_mismatch = st.session_state.get(mismatch_key)
    if pending_mismatch:
        matched_stint = pending_mismatch["matched_stint"]
        window_str = format_time_window(matched_stint["started_at"], matched_stint["ended_at"])
        st.warning(
            f"Updated catch time (**{pending_mismatch['caught_at'][-5:]}**) matches stint "
            f"**{matched_stint['swim_name']}** ({window_str}). Reassign catch to **{matched_stint['swim_name']}**?"
        )
        m_yes, m_no = st.columns(2)
        with m_yes:
            if st.button(f"Yes — Move to {matched_stint['swim_name']}", type="primary", use_container_width=True, key=f"log_cm_yes_{catch_id}"):
                update_catch(
                    catch_id=catch_id,
                    carp_type=catch["carp_type"],
                    rod=catch["rod"],
                    weight_grams=int(catch["weight_grams"]),
                    swim_name=matched_stint["swim_name"],
                    caught_at=catch["caught_at"],
                    description=catch.get("description") or "",
                    notes=catch.get("notes") or "",
                    swim_stint_id=int(matched_stint["id"]),
                    db_path=db_path,
                )
                st.session_state.pop(mismatch_key, None)
                st.session_state.pop(f"log_edit_catch_{catch_id}", None)
                st.rerun()
        with m_no:
            if st.button("No — Keep Current Swim", use_container_width=True, key=f"log_cm_no_{catch_id}"):
                st.session_state.pop(mismatch_key, None)
                st.session_state.pop(f"log_edit_catch_{catch_id}", None)
                st.rerun()
        return

    with st.container(border=True):
        st.caption(f"Editing Catch #{catch_id}")
        carp_type = st.segmented_control(
            "Carp Type",
            options=["Mirror", "Common"],
            default=catch["carp_type"],
            key=f"log_ce_type_{catch_id}",
        )
        rod = st.segmented_control(
            "Rod",
            options=["Left", "Middle", "Right"],
            default=catch["rod"],
            key=f"log_ce_rod_{catch_id}",
        )

        unit_mode = st.radio(
            "Weight Input Unit",
            options=["lb", "kg"],
            index=0 if primary_unit != "kg" else 1,
            format_func=lambda u: "UK lb / oz" if u == "lb" else "Kilograms (kg)",
            horizontal=True,
            key=f"log_ce_unit_{catch_id}",
        )
        if unit_mode == "lb":
            init_lb, init_oz = grams_to_lb_oz(int(catch["weight_grams"]))
            w1, w2 = st.columns(2)
            with w1:
                lbs = st.number_input("Pounds (lb)", min_value=0, max_value=100, value=init_lb, step=1, key=f"log_ce_lb_{catch_id}")
            with w2:
                oz = st.number_input("Ounces (oz)", min_value=0, max_value=15, value=init_oz, step=1, key=f"log_ce_oz_{catch_id}")
            new_grams = lb_oz_to_grams(int(lbs), int(oz))
        else:
            init_kg = grams_to_kg(int(catch["weight_grams"]))
            kg_val = st.number_input("Weight (kg)", min_value=0.05, max_value=50.0, value=init_kg, step=0.05, key=f"log_ce_kg_{catch_id}")
            new_grams = kg_to_grams(float(kg_val))

        swims_list = list(dict.fromkeys([catch["swim_name"]] + swim_options))
        swim_idx = swims_list.index(catch["swim_name"]) if catch["swim_name"] in swims_list else 0
        new_swim = st.selectbox("Swim", options=swims_list, index=swim_idx, key=f"log_ce_swim_{catch_id}")

        d_col, t_col = st.columns(2)
        with d_col:
            catch_d = st.date_input(
                "Date of Catch",
                value=caught_dt.date(),
                key=f"log_ce_d_{catch_id}",
            )
        with t_col:
            catch_t = st.time_input(
                "Time of Catch",
                value=caught_dt.time().replace(second=0, microsecond=0),
                key=f"log_ce_t_{catch_id}",
            )
        new_caught_at = _combine_date_and_time(catch_d, catch_t)

        t1, t2 = st.columns(2)
        with t1:
            new_bait = _render_optional_tackle_picker(
                label="Bait",
                known_values=get_known_baits(db_path=db_path),
                key_prefix=f"log_ce_bait_{catch_id}",
                current_value=catch.get("bait"),
                placeholder="e.g. Cell Boilie",
            )
        with t2:
            new_rig = _render_optional_tackle_picker(
                label="Rig",
                known_values=get_known_rigs(db_path=db_path),
                key_prefix=f"log_ce_rig_{catch_id}",
                current_value=catch.get("rig"),
                placeholder="e.g. Ronnie Rig",
            )

        desc_val = st.text_input("Fish Description", value=catch.get("description") or "", key=f"log_ce_desc_{catch_id}")
        notes_val = st.text_input("Notes", value=catch.get("notes") or "", key=f"log_ce_notes_{catch_id}")
        new_photo_bytes, remove_photo = render_catch_photo_editor_controls(
            catch.get("photo_key"),
            key_prefix=f"log_ce_{catch_id}",
            db_path=db_path,
        )

        b_save, b_del, b_close = st.columns(3)
        with b_save:
            if st.button("Save Catch", type="primary", use_container_width=True, key=f"log_ce_save_{catch_id}"):
                if not carp_type or not rod:
                    st.error("Please select both Carp Type and Rod.")
                elif new_grams <= 0:
                    st.error("Weight must be greater than zero.")
                else:
                    matching_stint = next(
                        (s for s in stints if s["swim_name"] == new_swim and (catch.get("swim_stint_id") in stint_by_id and s["id"] == catch.get("swim_stint_id"))),
                        None,
                    )
                    target_stint_id = matching_stint["id"] if matching_stint else catch.get("swim_stint_id")
                    env_kwargs, env_notice = resolve_environment_for_catch_edit(
                        lake_name=catch["lake_name"],
                        old_caught_at=catch["caught_at"],
                        new_caught_at=new_caught_at,
                        db_path=db_path,
                    )
                    photo_kwargs, obsolete_keys, photo_notice = resolve_photo_for_catch_edit(
                        existing_photo_key=catch.get("photo_key"),
                        new_raw_bytes=new_photo_bytes,
                        remove_photo=remove_photo,
                        db_path=db_path,
                    )
                    outcome = update_catch(
                        catch_id=catch_id,
                        carp_type=carp_type,
                        rod=rod,
                        weight_grams=new_grams,
                        swim_name=new_swim,
                        caught_at=new_caught_at,
                        description=desc_val,
                        notes=notes_val,
                        swim_stint_id=target_stint_id,
                        db_path=db_path,
                        bait=new_bait,
                        rig=new_rig,
                        **env_kwargs,
                        **photo_kwargs,
                    )
                    cleanup_deleted_catch_photos(obsolete_keys, db_path=db_path)
                    if env_notice:
                        st.toast(env_notice)
                    if photo_notice:
                        st.toast(photo_notice)
                    if outcome["stint_mismatch"]:
                        st.session_state[mismatch_key] = {
                            "matched_stint": outcome["stint_mismatch"],
                            "caught_at": new_caught_at,
                        }
                        st.rerun()
                    st.session_state.pop(f"log_edit_catch_{catch_id}", None)
                    st.session_state.pop(f"log_confirm_del_catch_{catch_id}", None)
                    st.rerun()
        with b_del:
            if st.button("Delete...", use_container_width=True, key=f"log_ce_del_btn_{catch_id}"):
                st.session_state[f"log_confirm_del_catch_{catch_id}"] = True
                st.rerun()
        with b_close:
            if st.button("Close", use_container_width=True, key=f"log_ce_close_{catch_id}"):
                st.session_state.pop(f"log_edit_catch_{catch_id}", None)
                st.session_state.pop(f"log_confirm_del_catch_{catch_id}", None)
                st.session_state.pop(mismatch_key, None)
                st.rerun()

        if st.session_state.get(f"log_confirm_del_catch_{catch_id}"):
            st.warning("Permanently delete this catch?")
            if st.button("Confirm Delete Catch", type="primary", key=f"log_ce_confirm_del_{catch_id}"):
                old_photo_key = catch.get("photo_key")
                delete_catch(catch_id, db_path=db_path)
                cleanup_deleted_catch_photos([old_photo_key], db_path=db_path)
                st.session_state.pop(f"log_edit_catch_{catch_id}", None)
                st.session_state.pop(f"log_confirm_del_catch_{catch_id}", None)
                st.rerun()


def render_log_tab(
    primary_unit: str = "lb",
    db_path: Path | str | None = None,
) -> None:
    """Render Tab 1: Active session controls, swim switcher, and carp catch logger."""
    active_session = get_active_session(db_path=db_path)

    # --- 1. NO ACTIVE SESSION: START SESSION CARD ---
    if not active_session:
        st.subheader("Start Fishing Session")
        known_lakes = get_known_lakes(db_path=db_path)
        lake_choice = st.selectbox(
            "Select Lake",
            options=["+ New Lake..."] + known_lakes,
            index=1 if known_lakes else 0,
        )
        lake_name = (
            st.text_input("New Lake Name", placeholder="e.g. Bluebell Swan Lake")
            if lake_choice == "+ New Lake..."
            else lake_choice
        )

        known_swims = get_swims_for_lake(lake_name, db_path=db_path) if lake_name else []
        swim_choice = st.selectbox(
            "Starting Swim",
            options=["+ New Swim..."] + known_swims,
            index=1 if known_swims else 0,
        )
        starting_swim = (
            st.text_input("Starting Swim Name", placeholder="e.g. Swim 4 / The Point")
            if swim_choice == "+ New Swim..."
            else swim_choice
        )

        start_t = st.time_input(
            "Session Start Time",
            value=datetime.now().time().replace(second=0, microsecond=0),
        )
        session_notes = st.text_input(
            "Session Notes (optional)",
            placeholder="Weather, wind direction, water temp...",
        )

        if st.button("START SESSION", type="primary", use_container_width=True):
            if not lake_name.strip() or not starting_swim.strip():
                st.error("Please enter both a Lake name and a Starting Swim.")
            else:
                start_session(
                    lake_name=lake_name,
                    starting_swim=starting_swim,
                    start_time=_combine_today_time(start_t),
                    notes=session_notes,
                    db_path=db_path,
                )
                st.rerun()
        return

    # --- 2. ACTIVE SESSION HEADER & SWIM SWITCHER ---
    session_id = int(active_session["id"])
    lake_name = active_session["lake_name"]
    active_stint = active_session.get("active_stint")
    current_swim = active_stint["swim_name"] if active_stint else "Unknown Swim"
    session_stints = get_session_stints(session_id, db_path=db_path)
    session_catches = query_catches(session_id=session_id, db_path=db_path)

    hdr_left, hdr_edit_sess, hdr_edit_stint = st.columns([4, 1, 1])
    with hdr_left:
        st.success(
            f"**{lake_name}** • Active Swim: **{current_swim}** "
            f"(Session: {format_duration(active_session['start_time'])})"
        )
    with hdr_edit_sess:
        st.write("")
        if st.button("Edit", key=f"btn_log_edit_sess_{session_id}", use_container_width=True):
            st.session_state[f"log_edit_sess_{session_id}"] = not st.session_state.get(
                f"log_edit_sess_{session_id}", False
            )
            st.rerun()
    with hdr_edit_stint:
        st.write("")
        if active_stint and st.button("Edit", key=f"btn_log_edit_stint_{active_stint['id']}", use_container_width=True):
            st.session_state[f"log_edit_stint_{active_stint['id']}"] = not st.session_state.get(
                f"log_edit_stint_{active_stint['id']}", False
            )
            st.rerun()

    if st.session_state.get(f"log_edit_sess_{session_id}"):
        _render_active_session_editor(
            active_session=active_session,
            stint_count=len(session_stints),
            catch_count=len(session_catches),
            db_path=db_path,
        )

    if active_stint and st.session_state.get(f"log_edit_stint_{active_stint['id']}"):
        stint_catches = [
            c for c in session_catches
            if c["swim_stint_id"] == active_stint["id"]
            or (c["swim_stint_id"] is None and c["swim_name"] == active_stint["swim_name"])
        ]
        _render_active_stint_editor(
            stint=active_stint,
            session_id=session_id,
            lake_name=lake_name,
            stint_catch_count=len(stint_catches),
            db_path=db_path,
        )

    with st.expander("Switch Swim / End Session", expanded=False):
        st.caption(
            f"Currently in **{current_swim}** since "
            f"{datetime.fromisoformat(active_stint['started_at']).strftime('%H:%M') if active_stint else '--:--'}"
        )
        lake_swims = [
            s for s in get_swims_for_lake(lake_name, db_path=db_path) if s != current_swim
        ]
        next_swim_choice = st.selectbox(
            "Move to Swim",
            options=["+ New Swim..."] + lake_swims,
            key="switch_swim_select",
        )
        next_swim = (
            st.text_input("New Swim Name", placeholder="e.g. Swim 7", key="switch_swim_text")
            if next_swim_choice == "+ New Swim..."
            else next_swim_choice
        )
        switch_t = st.time_input(
            "Time Switched (defaults to now)",
            value=datetime.now().time().replace(second=0, microsecond=0),
            key="switch_time_input",
        )

        col_sw, col_end = st.columns(2)
        with col_sw:
            if st.button("SWITCH SWIM", use_container_width=True):
                if not next_swim.strip():
                    st.error("Enter a swim name to switch to.")
                else:
                    try:
                        switch_swim(
                            session_id=session_id,
                            new_swim_name=next_swim,
                            switched_at=_combine_today_time(switch_t),
                            db_path=db_path,
                        )
                        st.rerun()
                    except ValueError as err:
                        st.error(str(err))
        with col_end:
            if st.button("END SESSION", type="secondary", use_container_width=True):
                end_session(session_id, db_path=db_path)
                st.rerun()

    st.divider()

    # --- 3. RETROACTIVE SWIM STINT PROMPT (IF TRIGGERED) ---
    pending = st.session_state.get("pending_catch_mismatch")
    if pending:
        matched_stint = pending["matched_stint"]
        window_str = format_time_window(matched_stint["started_at"], matched_stint["ended_at"])
        st.warning(
            f"Catch time **{pending['caught_at'][-5:]}** falls inside an earlier swim stint: "
            f"**{matched_stint['swim_name']}** ({window_str}). Should this catch be logged under "
            f"**{matched_stint['swim_name']}** instead of **{pending['chosen_swim']}**?"
        )
        c_yes, c_no = st.columns(2)
        with c_yes:
            if st.button(f"Yes — Log in {matched_stint['swim_name']}", type="primary", use_container_width=True):
                payload = pending["payload"]
                payload["swim_name"] = matched_stint["swim_name"]
                payload["swim_stint_id"] = matched_stint["id"]
                log_catch(**payload, db_path=db_path)
                del st.session_state["pending_catch_mismatch"]
                st.toast("Catch saved under earlier swim!")
                st.rerun()
        with c_no:
            if st.button(f"No — Keep {pending['chosen_swim']}", use_container_width=True):
                payload = pending["payload"]
                log_catch(**payload, db_path=db_path)
                del st.session_state["pending_catch_mismatch"]
                st.toast("Catch saved!")
                st.rerun()
        return

    # --- 4. CARP CATCH ENTRY FORM ---
    st.subheader("Log Carp Catch")

    carp_type = st.segmented_control(
        "Carp Type",
        options=["Mirror", "Common"],
        default="Mirror",
    )
    rod = st.segmented_control(
        "Rod",
        options=["Left", "Middle", "Right"],
        default="Middle",
    )

    unit_toggle = st.radio(
        "Weight Unit",
        options=["lb", "kg"],
        index=0 if primary_unit != "kg" else 1,
        format_func=lambda u: "UK lb / oz" if u == "lb" else "Kilograms (kg)",
        horizontal=True,
    )

    if unit_toggle == "lb":
        w_col1, w_col2 = st.columns(2)
        with w_col1:
            lbs = st.number_input("Pounds (lb)", min_value=0, max_value=100, value=12, step=1)
        with w_col2:
            oz = st.number_input("Ounces (oz)", min_value=0, max_value=15, value=0, step=1)
        weight_grams = lb_oz_to_grams(int(lbs), int(oz))
    else:
        kg_val = st.number_input("Weight (kg)", min_value=0.1, max_value=50.0, value=5.50, step=0.05)
        weight_grams = kg_to_grams(float(kg_val))

    session_swim_names = list(
        dict.fromkeys(
            [s["swim_name"] for s in session_stints] + get_swims_for_lake(lake_name, db_path=db_path)
        )
    )
    default_idx = session_swim_names.index(current_swim) if current_swim in session_swim_names else 0
    selected_swim = st.selectbox("Swim Caught In", options=session_swim_names, index=default_idx)

    now_dt = datetime.now()
    nd_col, nt_col = st.columns(2)
    with nd_col:
        catch_d = st.date_input(
            "Date of Catch",
            value=now_dt.date(),
            key="log_new_catch_d",
        )
    with nt_col:
        catch_t = st.time_input(
            "Time of Catch",
            value=now_dt.time().replace(second=0, microsecond=0),
            key="log_new_catch_t",
        )
    caught_at_iso = _combine_date_and_time(catch_d, catch_t)

    moon_info = calculate_moon_details(datetime.fromisoformat(caught_at_iso))
    st.caption(f"Moon Phase at Catch: **{format_moon_label(moon_info['illumination_pct'], moon_info['phase_name'])}**")

    t_col1, t_col2 = st.columns(2)
    with t_col1:
        selected_bait = _render_optional_tackle_picker(
            label="Bait (optional)",
            known_values=get_known_baits(db_path=db_path),
            key_prefix="log_new_bait",
            current_value=None,
            placeholder="e.g. Cell Boilie",
        )
    with t_col2:
        selected_rig = _render_optional_tackle_picker(
            label="Rig (optional)",
            known_values=get_known_rigs(db_path=db_path),
            key_prefix="log_new_rig",
            current_value=None,
            placeholder="e.g. Ronnie Rig",
        )

    description = st.text_input(
        "Fish Description",
        placeholder="e.g. Dark plated mirror, split tail, apple slice scales...",
    )
    notes = st.text_input(
        "Notes (optional)",
        placeholder="e.g. Over hemp & crushed boilies, tight to far margin...",
    )
    new_photo_bytes = render_new_catch_photo_uploader(st.session_state)

    if st.button("LOG CATCH", type="primary", use_container_width=True):
        if not carp_type or not rod:
            st.error("Please select both Carp Type (Mirror/Common) and Rod (Left/Middle/Right).")
            return
        if weight_grams <= 0:
            st.error("Weight must be greater than zero.")
            return

        stint_for_time = find_stint_for_timestamp(session_id, caught_at_iso, db_path=db_path)
        chosen_stint_id = (
            active_stint["id"]
            if (active_stint and selected_swim == active_stint["swim_name"])
            else None
        )

        env_kwargs, env_notice = resolve_environment_for_new_catch(
            lake_name=lake_name,
            caught_at=caught_at_iso,
            db_path=db_path,
        )
        photo_key, photo_notice = upload_optional_catch_photo(
            new_photo_bytes,
            db_path=db_path,
        )
        if new_photo_bytes:
            bump_new_catch_photo_nonce(st.session_state)

        payload = {
            "session_id": session_id,
            "lake_name": lake_name,
            "swim_name": selected_swim,
            "carp_type": carp_type,
            "rod": rod,
            "weight_grams": weight_grams,
            "caught_at": caught_at_iso,
            "swim_stint_id": chosen_stint_id,
            "moon_illumination_pct": moon_info["illumination_pct"],
            "moon_phase": moon_info["phase_name"],
            "description": description,
            "notes": notes,
            "bait": selected_bait,
            "rig": selected_rig,
            "photo_key": photo_key,
            **env_kwargs,
        }

        if stint_for_time and stint_for_time["swim_name"] != selected_swim:
            st.session_state["pending_catch_mismatch"] = {
                "matched_stint": stint_for_time,
                "chosen_swim": selected_swim,
                "caught_at": caught_at_iso,
                "payload": payload,
            }
            if photo_notice:
                st.toast(photo_notice)
            st.rerun()

        log_catch(**payload, db_path=db_path)
        st.toast(f"Logged {carp_type} carp on {rod} rod!")
        if env_notice:
            st.toast(env_notice)
        if photo_notice:
            st.toast(photo_notice)
        st.rerun()

    # --- 5. RECENT CATCHES IN ACTIVE SESSION ---
    if session_catches:
        st.divider()
        st.subheader("Active Session Catches")
        for c in session_catches:
            catch_id = int(c["id"])
            catch_time = datetime.fromisoformat(c["caught_at"]).strftime("%H:%M")
            moon_str = format_moon_label(c["moon_illumination_pct"], c["moon_phase"])
            tackle_str = format_bait_rig_caption(c.get("bait"), c.get("rig"))
            weather_str = format_weather_caption(c)
            with st.container(border=True):
                c_left, c_right = st.columns([5, 1])
                with c_left:
                    st.markdown(
                        f"**{c['carp_type']} Carp** • **{format_weight(c['weight_grams'], primary_unit)}** "
                        f"— **{c['rod']} Rod** (`{c['swim_name']}` @ `{catch_time}`)"
                    )
                with c_right:
                    if st.button("Edit", key=f"btn_log_edit_catch_{catch_id}", use_container_width=True):
                        st.session_state[f"log_edit_catch_{catch_id}"] = not st.session_state.get(
                            f"log_edit_catch_{catch_id}", False
                        )
                        st.rerun()
                st.caption(f"Moon: {moon_str}")
                if weather_str:
                    st.caption(weather_str)
                if tackle_str:
                    st.caption(tackle_str)
                if c.get("description"):
                    st.write(f"Fish: {c['description']}")
                if c.get("notes"):
                    st.caption(f"Notes: {c['notes']}")
                render_catch_photo_card(
                    c.get("photo_key"),
                    db_path=db_path,
                    caption=f"{c['carp_type']} Carp • {format_weight(c['weight_grams'], primary_unit)}",
                )

                if st.session_state.get(f"log_edit_catch_{catch_id}"):
                    _render_log_catch_editor(
                        catch=c,
                        session_id=session_id,
                        swim_options=session_swim_names,
                        primary_unit=primary_unit,
                        db_path=db_path,
                    )