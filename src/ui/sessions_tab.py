from __future__ import annotations

from datetime import datetime
from pathlib import Path

import streamlit as st

from src.database.db import (
    delete_catch,
    delete_session,
    delete_swim_stint,
    get_all_sessions,
    get_known_baits,
    get_known_lakes,
    get_known_rigs,
    get_photo_keys_for_session,
    get_photo_keys_for_stint,
    get_previous_stint,
    get_session_stints,
    get_swims_for_lake,
    query_catches,
    update_catch,
    update_session,
    update_swim_stint,
)
from src.ui.formatting import (
    format_carp_ratio,
    format_duration,
    format_time_window,
    format_weight,
    grams_to_kg,
    grams_to_lb_oz,
    kg_to_grams,
    lb_oz_to_grams,
)
from src.ui.log_tab import (
    ADD_NEW_OPTION,
    build_optional_select_options,
    format_bait_rig_caption,
    format_weather_caption,
    resolve_environment_for_catch_edit,
    resolve_optional_select_value,
)
from src.ui.photo_ui import (
    cleanup_deleted_catch_photos,
    render_catch_photo_card,
    render_catch_photo_editor_controls,
    resolve_photo_for_catch_edit,
)
from src.utils.moon import format_moon_label


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def _format_iso_minute(dt: datetime) -> str:
    return dt.replace(second=0, microsecond=0).isoformat(timespec="minutes")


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


def _render_session_editor(
    session: dict,
    stint_count: int,
    catch_count: int,
    db_path: Path | str | None = None,
) -> None:
    session_id = int(session["id"])
    start_dt = _parse_iso_dt(session["start_time"]) or datetime.now()
    end_dt = _parse_iso_dt(session.get("end_time"))
    known_lakes = get_known_lakes(db_path=db_path)
    lake_options = list(dict.fromkeys([session["lake_name"]] + known_lakes))

    with st.container(border=True):
        st.caption(f"Editing Session #{session_id}")
        lake_choice = st.selectbox(
            "Lake",
            options=lake_options + ["+ New Lake..."],
            index=0,
            key=f"sess_edit_lake_sel_{session_id}",
        )
        lake_name = (
            st.text_input("Lake Name", value=session["lake_name"], key=f"sess_edit_lake_txt_{session_id}")
            if lake_choice == "+ New Lake..."
            else lake_choice
        )

        c1, c2 = st.columns(2)
        with c1:
            start_d = st.date_input("Start Date", value=start_dt.date(), key=f"sess_edit_sd_{session_id}")
            start_t = st.time_input(
                "Start Time",
                value=start_dt.time().replace(second=0, microsecond=0),
                key=f"sess_edit_st_{session_id}",
            )
        with c2:
            has_end = st.checkbox("Session Ended", value=end_dt is not None, key=f"sess_edit_has_end_{session_id}")
            if has_end:
                default_end = end_dt or datetime.now()
                end_d = st.date_input("End Date", value=default_end.date(), key=f"sess_edit_ed_{session_id}")
                end_t = st.time_input(
                    "End Time",
                    value=default_end.time().replace(second=0, microsecond=0),
                    key=f"sess_edit_et_{session_id}",
                )
                end_iso: str | None = _format_iso_minute(datetime.combine(end_d, end_t))
            else:
                end_iso = None

        notes_val = st.text_input(
            "Session Notes",
            value=session.get("notes") or "",
            key=f"sess_edit_notes_{session_id}",
        )
        start_iso = _format_iso_minute(datetime.combine(start_d, start_t))

        b_save, b_del, b_cancel = st.columns(3)
        with b_save:
            if st.button("Save Changes", type="primary", use_container_width=True, key=f"sess_save_{session_id}"):
                try:
                    update_session(
                        session_id=session_id,
                        lake_name=lake_name,
                        start_time=start_iso,
                        end_time=end_iso,
                        notes=notes_val,
                        db_path=db_path,
                    )
                    st.session_state.pop(f"editing_session_{session_id}", None)
                    st.session_state.pop(f"confirm_del_session_{session_id}", None)
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))
        with b_del:
            if st.button("Delete...", use_container_width=True, key=f"sess_del_toggle_{session_id}"):
                st.session_state[f"confirm_del_session_{session_id}"] = True
                st.rerun()
        with b_cancel:
            if st.button("Close", use_container_width=True, key=f"sess_close_{session_id}"):
                st.session_state.pop(f"editing_session_{session_id}", None)
                st.session_state.pop(f"confirm_del_session_{session_id}", None)
                st.rerun()

        if st.session_state.get(f"confirm_del_session_{session_id}"):
            st.warning(
                f"Deleting this session will also remove **{stint_count}** swim stint(s) and **{catch_count}** catch(es)."
            )
            if st.button("Confirm Delete Session", type="primary", key=f"sess_confirm_del_{session_id}"):
                photo_keys = get_photo_keys_for_session(session_id, db_path=db_path)
                delete_session(session_id, db_path=db_path)
                cleanup_deleted_catch_photos(photo_keys, db_path=db_path)
                st.session_state.pop(f"editing_session_{session_id}", None)
                st.session_state.pop(f"confirm_del_session_{session_id}", None)
                st.rerun()


def _render_stint_editor(
    stint: dict,
    session_id: int,
    lake_name: str,
    stint_catch_count: int,
    db_path: Path | str | None = None,
) -> None:
    stint_id = int(stint["id"])
    start_dt = _parse_iso_dt(stint["started_at"]) or datetime.now()
    end_dt = _parse_iso_dt(stint.get("ended_at"))
    is_active_stint = stint.get("ended_at") is None
    prev_stint = get_previous_stint(session_id, excluding_stint_id=stint_id, db_path=db_path)

    known_swims = get_swims_for_lake(lake_name, db_path=db_path)
    swim_options = list(dict.fromkeys([stint["swim_name"]] + known_swims))

    with st.container(border=True):
        st.caption(f"Editing Swim Stint: {stint['swim_name']}")
        swim_choice = st.selectbox(
            "Swim",
            options=swim_options + ["+ New Swim..."],
            index=0,
            key=f"stint_edit_swim_sel_{stint_id}",
        )
        swim_name = (
            st.text_input("Swim Name", value=stint["swim_name"], key=f"stint_edit_swim_txt_{stint_id}")
            if swim_choice == "+ New Swim..."
            else swim_choice
        )

        c1, c2 = st.columns(2)
        with c1:
            start_d = st.date_input("Stint Start Date", value=start_dt.date(), key=f"stint_edit_sd_{stint_id}")
            start_t = st.time_input(
                "Stint Start Time",
                value=start_dt.time().replace(second=0, microsecond=0),
                key=f"stint_edit_st_{stint_id}",
            )
        with c2:
            has_end = st.checkbox("Stint Ended", value=end_dt is not None, key=f"stint_edit_has_end_{stint_id}")
            if has_end:
                default_end = end_dt or datetime.now()
                end_d = st.date_input("Stint End Date", value=default_end.date(), key=f"stint_edit_ed_{stint_id}")
                end_t = st.time_input(
                    "Stint End Time",
                    value=default_end.time().replace(second=0, microsecond=0),
                    key=f"stint_edit_et_{stint_id}",
                )
                end_iso: str | None = _format_iso_minute(datetime.combine(end_d, end_t))
            else:
                end_iso = None

        start_iso = _format_iso_minute(datetime.combine(start_d, start_t))

        b_save, b_del, b_cancel = st.columns(3)
        with b_save:
            if st.button("Save Stint", type="primary", use_container_width=True, key=f"stint_save_{stint_id}"):
                try:
                    update_swim_stint(
                        stint_id=stint_id,
                        swim_name=swim_name,
                        started_at=start_iso,
                        ended_at=end_iso,
                        db_path=db_path,
                    )
                    st.session_state.pop(f"editing_stint_{stint_id}", None)
                    st.session_state.pop(f"confirm_del_stint_{stint_id}", None)
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))
        with b_del:
            if st.button("Delete...", use_container_width=True, key=f"stint_del_toggle_{stint_id}"):
                st.session_state[f"confirm_del_stint_{stint_id}"] = True
                st.rerun()
        with b_cancel:
            if st.button("Close", use_container_width=True, key=f"stint_close_{stint_id}"):
                st.session_state.pop(f"editing_stint_{stint_id}", None)
                st.session_state.pop(f"confirm_del_stint_{stint_id}", None)
                st.rerun()

        if st.session_state.get(f"confirm_del_stint_{stint_id}"):
            if is_active_stint:
                if prev_stint:
                    st.warning(
                        f"Deleting this active swim stint will return you to the previous stint "
                        f"(**{prev_stint['swim_name']}**) and remove **{stint_catch_count}** catch(es) in this stint."
                    )
                else:
                    st.warning(
                        f"Deleting this active swim stint will remove **{stint_catch_count}** catch(es) "
                        f"in this stint (no earlier stint exists in this session)."
                    )
            else:
                st.warning(
                    f"Deleting this swim stint will also remove **{stint_catch_count}** catch(es) logged in it."
                )

            if st.button("Confirm Delete Stint", type="primary", key=f"stint_confirm_del_{stint_id}"):
                photo_keys = get_photo_keys_for_stint(stint_id, db_path=db_path)
                delete_swim_stint(stint_id, db_path=db_path)
                cleanup_deleted_catch_photos(photo_keys, db_path=db_path)
                st.session_state.pop(f"editing_stint_{stint_id}", None)
                st.session_state.pop(f"confirm_del_stint_{stint_id}", None)
                st.rerun()


def _render_catch_editor(
    catch: dict,
    session_id: int,
    swim_options: list[str],
    primary_unit: str,
    db_path: Path | str | None = None,
) -> None:
    catch_id = int(catch["id"])
    caught_dt = _parse_iso_dt(catch["caught_at"]) or datetime.now()
    stints = get_session_stints(session_id, db_path=db_path)
    stint_by_id = {int(s["id"]): s for s in stints}

    mismatch_key = f"catch_stint_mismatch_{catch_id}"
    pending_mismatch = st.session_state.get(mismatch_key)
    if pending_mismatch:
        matched_stint = pending_mismatch["matched_stint"]
        window_str = format_time_window(matched_stint["started_at"], matched_stint["ended_at"])
        st.warning(
            f"Updated catch time (**{pending_mismatch['caught_at'][-5:]}**) falls inside stint "
            f"**{matched_stint['swim_name']}** ({window_str}). Reassign catch to **{matched_stint['swim_name']}**?"
        )
        m_yes, m_no = st.columns(2)
        with m_yes:
            if st.button(f"Yes — Move to {matched_stint['swim_name']}", type="primary", use_container_width=True, key=f"cm_yes_{catch_id}"):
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
                st.session_state.pop(f"editing_catch_{catch_id}", None)
                st.rerun()
        with m_no:
            if st.button("No — Keep Current Swim", use_container_width=True, key=f"cm_no_{catch_id}"):
                st.session_state.pop(mismatch_key, None)
                st.session_state.pop(f"editing_catch_{catch_id}", None)
                st.rerun()
        return

    with st.container(border=True):
        st.caption(f"Editing Catch #{catch_id}")
        carp_type = st.segmented_control(
            "Carp Type",
            options=["Mirror", "Common"],
            default=catch["carp_type"],
            key=f"catch_edit_type_{catch_id}",
        )
        rod = st.segmented_control(
            "Rod",
            options=["Left", "Middle", "Right"],
            default=catch["rod"],
            key=f"catch_edit_rod_{catch_id}",
        )

        unit_mode = st.radio(
            "Weight Input Unit",
            options=["lb", "kg"],
            index=0 if primary_unit != "kg" else 1,
            format_func=lambda u: "UK lb / oz" if u == "lb" else "Kilograms (kg)",
            horizontal=True,
            key=f"catch_edit_unit_{catch_id}",
        )

        if unit_mode == "lb":
            init_lb, init_oz = grams_to_lb_oz(int(catch["weight_grams"]))
            w1, w2 = st.columns(2)
            with w1:
                lbs = st.number_input("Pounds (lb)", min_value=0, max_value=100, value=init_lb, step=1, key=f"catch_edit_lb_{catch_id}")
            with w2:
                oz = st.number_input("Ounces (oz)", min_value=0, max_value=15, value=init_oz, step=1, key=f"catch_edit_oz_{catch_id}")
            new_grams = lb_oz_to_grams(int(lbs), int(oz))
        else:
            init_kg = grams_to_kg(int(catch["weight_grams"]))
            kg_val = st.number_input("Weight (kg)", min_value=0.05, max_value=50.0, value=init_kg, step=0.05, key=f"catch_edit_kg_{catch_id}")
            new_grams = kg_to_grams(float(kg_val))

        swims_list = list(dict.fromkeys([catch["swim_name"]] + swim_options))
        swim_idx = swims_list.index(catch["swim_name"]) if catch["swim_name"] in swims_list else 0
        new_swim = st.selectbox("Swim", options=swims_list, index=swim_idx, key=f"catch_edit_swim_{catch_id}")

        t_col1, t_col2 = st.columns(2)
        with t_col1:
            catch_d = st.date_input("Catch Date", value=caught_dt.date(), key=f"catch_edit_d_{catch_id}")
        with t_col2:
            catch_t = st.time_input(
                "Catch Time",
                value=caught_dt.time().replace(second=0, microsecond=0),
                key=f"catch_edit_t_{catch_id}",
            )
        new_caught_at = _format_iso_minute(datetime.combine(catch_d, catch_t))

        t1, t2 = st.columns(2)
        with t1:
            new_bait = _render_optional_tackle_picker(
                label="Bait",
                known_values=get_known_baits(db_path=db_path),
                key_prefix=f"sess_ce_bait_{catch_id}",
                current_value=catch.get("bait"),
                placeholder="e.g. Cell Boilie",
            )
        with t2:
            new_rig = _render_optional_tackle_picker(
                label="Rig",
                known_values=get_known_rigs(db_path=db_path),
                key_prefix=f"sess_ce_rig_{catch_id}",
                current_value=catch.get("rig"),
                placeholder="e.g. Ronnie Rig",
            )

        desc_val = st.text_input(
            "Fish Description",
            value=catch.get("description") or "",
            key=f"catch_edit_desc_{catch_id}",
        )
        notes_val = st.text_input(
            "Notes",
            value=catch.get("notes") or "",
            key=f"catch_edit_notes_{catch_id}",
        )
        new_photo_bytes, remove_photo = render_catch_photo_editor_controls(
            catch.get("photo_key"),
            key_prefix=f"sess_ce_{catch_id}",
            db_path=db_path,
        )

        b_save, b_del, b_cancel = st.columns(3)
        with b_save:
            if st.button("Save Catch", type="primary", use_container_width=True, key=f"catch_save_{catch_id}"):
                if not carp_type or not rod:
                    st.error("Select both Carp Type and Rod.")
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
                    st.session_state.pop(f"editing_catch_{catch_id}", None)
                    st.session_state.pop(f"confirm_del_catch_{catch_id}", None)
                    st.rerun()
        with b_del:
            if st.button("Delete...", use_container_width=True, key=f"catch_del_toggle_{catch_id}"):
                st.session_state[f"confirm_del_catch_{catch_id}"] = True
                st.rerun()
        with b_cancel:
            if st.button("Close", use_container_width=True, key=f"catch_close_{catch_id}"):
                st.session_state.pop(f"editing_catch_{catch_id}", None)
                st.session_state.pop(f"confirm_del_catch_{catch_id}", None)
                st.session_state.pop(mismatch_key, None)
                st.rerun()

        if st.session_state.get(f"confirm_del_catch_{catch_id}"):
            st.warning("Permanently remove this catch record?")
            if st.button("Confirm Delete Catch", type="primary", key=f"catch_confirm_del_{catch_id}"):
                old_photo_key = catch.get("photo_key")
                delete_catch(catch_id, db_path=db_path)
                cleanup_deleted_catch_photos([old_photo_key], db_path=db_path)
                st.session_state.pop(f"editing_catch_{catch_id}", None)
                st.session_state.pop(f"confirm_del_catch_{catch_id}", None)
                st.rerun()


def render_sessions_tab(
    primary_unit: str = "lb",
    db_path: Path | str | None = None,
) -> None:
    """Render Tab 2: Session summary, swim timeline windows, and session catch list."""
    sessions = get_all_sessions(db_path=db_path)
    if not sessions:
        st.info("No sessions logged yet. Start your first session in the Log tab!")
        return

    session_labels = {
        s["id"]: (
            f"{s['lake_name']} — {datetime.fromisoformat(s['start_time']).strftime('%d %b %Y %H:%M')} "
            f"({'Active' if not s['end_time'] else 'Closed'} • {s['total_catches']} carp)"
        )
        for s in sessions
    }

    sel_col, edit_sess_col = st.columns([5, 1])
    with sel_col:
        selected_id = st.selectbox(
            "Select Session",
            options=[s["id"] for s in sessions],
            format_func=lambda sid: session_labels[sid],
        )
    with edit_sess_col:
        st.write("")
        if st.button("Edit", key=f"btn_edit_sess_{selected_id}", use_container_width=True):
            st.session_state[f"editing_session_{selected_id}"] = not st.session_state.get(
                f"editing_session_{selected_id}", False
            )
            st.rerun()

    session = next(s for s in sessions if s["id"] == selected_id)
    stints = get_session_stints(selected_id, db_path=db_path)
    catches = query_catches(session_id=selected_id, db_path=db_path)

    if st.session_state.get(f"editing_session_{selected_id}"):
        _render_session_editor(
            session=session,
            stint_count=len(stints),
            catch_count=len(catches),
            db_path=db_path,
        )

    # --- 1. SESSION SUMMARY KPIs ---
    m1, m2, m3 = st.columns(3)
    m1.metric("Session Length", format_duration(session["start_time"], session["end_time"]))
    m2.metric("Total Carp", session["total_catches"])
    m3.metric("Swims Fished", len({st["swim_name"] for st in stints}))

    mirror_count = session["mirror_count"] or 0
    common_count = session["common_count"] or 0
    st.caption(f"Variety Split: **{format_carp_ratio(mirror_count, common_count)}**")
    if session.get("notes"):
        st.caption(f"Session Notes: {session['notes']}")

    # --- 2. SWIM TIMELINE LEDGER ---
    st.subheader("Swim Timeline")
    for idx, stint in enumerate(stints, start=1):
        window = format_time_window(stint["started_at"], stint["ended_at"])
        dur = format_duration(stint["started_at"], stint["ended_at"])
        stint_catches = [
            c for c in catches
            if c["swim_stint_id"] == stint["id"] or (c["swim_stint_id"] is None and c["swim_name"] == stint["swim_name"])
        ]
        row_c1, row_c2 = st.columns([5, 1])
        with row_c1:
            st.markdown(
                f"**{idx}. {stint['swim_name']}** — `{window}` ({dur}) • **{len(stint_catches)} carp**"
            )
        with row_c2:
            if st.button("Edit", key=f"btn_edit_stint_{stint['id']}", use_container_width=True):
                st.session_state[f"editing_stint_{stint['id']}"] = not st.session_state.get(
                    f"editing_stint_{stint['id']}", False
                )
                st.rerun()

        if st.session_state.get(f"editing_stint_{stint['id']}"):
            _render_stint_editor(
                stint=stint,
                session_id=selected_id,
                lake_name=session["lake_name"],
                stint_catch_count=len(stint_catches),
                db_path=db_path,
            )

    st.divider()

    # --- 3. SESSION CATCHES ---
    st.subheader("Session Catches")
    if not catches:
        st.info("No carp logged in this session yet.")
        return

    swim_options = list(dict.fromkeys([st["swim_name"] for st in stints] + [c["swim_name"] for c in catches]))

    for c in catches:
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
                if st.button("Edit", key=f"btn_edit_catch_{catch_id}", use_container_width=True):
                    st.session_state[f"editing_catch_{catch_id}"] = not st.session_state.get(
                        f"editing_catch_{catch_id}", False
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

            if st.session_state.get(f"editing_catch_{catch_id}"):
                _render_catch_editor(
                    catch=c,
                    session_id=selected_id,
                    swim_options=swim_options,
                    primary_unit=primary_unit,
                    db_path=db_path,
                )