from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from src.database.env import (
    build_backup_filename,
    get_environment_label,
    is_database_empty,
)
from src.database.transfer_db import (
    DEFAULT_DB_PATH,
    connect_db,
    export_v2_bundle_json,
    import_v2_bundle,
    preview_import_bundle,
)
from src.utils.transfer import AnomalyFlag


def apply_anomaly_edits(
    payload: dict[str, Any],
    edits: dict[tuple[str, str, str], str],
) -> dict[str, Any]:
    """Return a deep-copied v2.0/v2.1 bundle with manual anomaly edits applied.

    `edits` maps `(entity_type, ref_id, field_name) -> new_value`.
    Supported targets:
- ("session", temp_session_id, "start_time" | "end_time" | "lake_name" | "notes")
- ("stint", temp_stint_id, "swim_name" | "started_at" | "ended_at")
- ("catch", catch_ref, "caught_at" | "swim_name" | "rod" | "carp_type")
    """
    updated = copy.deepcopy(payload)
    for s_idx, sess in enumerate(updated.get("sessions", [])):
        temp_sid = str(sess.get("temp_session_id") or f"sess_{s_idx + 1:03d}")
        for field_name in ("start_time", "end_time", "lake_name", "notes"):
            key = ("session", temp_sid, field_name)
            if key in edits:
                val = edits[key].strip()
                sess[field_name] = None if (field_name == "end_time" and val == "") else val

        for t_idx, stint in enumerate(sess.get("swim_stints", [])):
            temp_tid = str(stint.get("temp_stint_id") or f"{temp_sid}_stint_{t_idx + 1:02d}")
            for field_name in ("swim_name", "started_at", "ended_at"):
                key = ("stint", temp_tid, field_name)
                if key in edits:
                    val = edits[key].strip()
                    stint[field_name] = None if (field_name == "ended_at" and val == "") else val

        for c_idx, catch in enumerate(sess.get("catches", [])):
            catch_ref = str(catch.get("catch_ref") or f"{temp_sid}_catch_{c_idx + 1:02d}")
            for field_name in ("caught_at", "swim_name", "rod", "carp_type"):
                key = ("catch", catch_ref, field_name)
                if key in edits:
                    catch[field_name] = edits[key].strip()

    return updated


def resolve_deflagged_refs(skip_selections: dict[str, bool]) -> set[str]:
    """Convert `{catch_ref: keep_flagged_to_skip}` UI checkboxes into deflagged catch_refs.

    When a user unchecks a flagged match (`keep_flagged_to_skip == False`), it is deflagged
    and will be imported despite matching the 4-field rule.
    """
    return {catch_ref for catch_ref, keep_flagged in skip_selections.items() if not keep_flagged}


def is_import_allowed(is_demo_mode: bool) -> bool:
    """Return False in Public Demo Mode so visitors see the Import UI without mutating data."""
    return not is_demo_mode


def build_export_source(is_test_mode: bool, *, is_demo_mode: bool = False) -> str:
    """Return the canonical JSON `source` tag for Live, Test, or Demo exports."""
    if is_demo_mode:
        return "fishing_tracker_pwa_v2_demo_export"
    if is_test_mode:
        return "fishing_tracker_pwa_v2_test_export"
    return "fishing_tracker_pwa_v2"


def should_prompt_pre_import_backup(db_path: str | Path) -> bool:
    """Return True if the target database has any data and should prompt for a backup."""
    return not is_database_empty(db_path)


def build_pre_import_backup_payload(
    db_path: str | Path,
    is_test_mode: bool,
    now: datetime | None = None,
    *,
    is_demo_mode: bool = False,
) -> tuple[str, str, str]:
    """Build `(json_text, filename, button_label)` for the pre-import browser download."""
    env_label = get_environment_label(is_test_mode, is_demo_mode=is_demo_mode)
    if is_demo_mode:
        source = "fishing_tracker_pwa_v2_demo_backup"
    elif is_test_mode:
        source = "fishing_tracker_pwa_v2_test_backup"
    else:
        source = "fishing_tracker_pwa_v2_live_backup"
    json_text = export_v2_bundle_json(source=source, db_path=db_path)
    filename = build_backup_filename(
        is_test_mode=is_test_mode,
        now=now,
        is_demo_mode=is_demo_mode,
    )
    button_label = f"Download {env_label} Backup (Recommended)"
    return json_text, filename, button_label


def can_execute_import(
    mode: str,
    confirm_replace: bool,
    needs_backup_prompt: bool,
    backup_downloaded: bool,
    skip_backup: bool,
    *,
    is_demo_mode: bool = False,
) -> bool:
    """Pure gate deciding whether the Run Import button should be enabled."""
    if is_demo_mode:
        return False
    if mode == "replace" and not confirm_replace:
        return False
    if needs_backup_prompt and not (backup_downloaded or skip_backup):
        return False
    return True


def _mark_pre_import_backup_downloaded() -> None:
    st.session_state["transfer_pre_import_backup_downloaded"] = True


def _get_current_value_for_anomaly(payload: dict[str, Any], flag: AnomalyFlag) -> str:
    for s_idx, sess in enumerate(payload.get("sessions", [])):
        temp_sid = str(sess.get("temp_session_id") or f"sess_{s_idx + 1:03d}")
        if flag.entity_type == "session" and temp_sid == flag.ref_id:
            val = sess.get(flag.field_name)
            return "" if val is None else str(val)

        for t_idx, stint in enumerate(sess.get("swim_stints", [])):
            temp_tid = str(stint.get("temp_stint_id") or f"{temp_sid}_stint_{t_idx + 1:02d}")
            if flag.entity_type == "stint" and temp_tid == flag.ref_id:
                val = stint.get(flag.field_name)
                return "" if val is None else str(val)

        for c_idx, catch in enumerate(sess.get("catches", [])):
            catch_ref = str(catch.get("catch_ref") or f"{temp_sid}_catch_{c_idx + 1:02d}")
            if flag.entity_type == "catch" and catch_ref == flag.ref_id:
                val = catch.get(flag.field_name)
                return "" if val is None else str(val)
    return ""


def _fetch_export_filter_options(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[list[str], list[tuple[int, str]]]:
    conn = connect_db(db_path)
    try:
        lake_rows = conn.execute(
            "SELECT DISTINCT lake_name FROM sessions ORDER BY lake_name ASC"
        ).fetchall()
        lakes = ["All"] + [str(r["lake_name"]) for r in lake_rows if r["lake_name"]]

        sess_rows = conn.execute(
            "SELECT id, lake_name, start_time FROM sessions ORDER BY start_time DESC, id DESC"
        ).fetchall()
        sessions = [
            (int(r["id"]), f"#{r['id']} — {r['lake_name']} ({str(r['start_time'])[:10]})")
            for r in sess_rows
        ]
        return lakes, sessions
    finally:
        conn.close()


def _render_demo_locked_import_showcase() -> None:
    """Render the Import JSON workflow in a read-only showcase state for Portfolio Demo visitors."""
    st.info(
        "**Portfolio Demo Showcase:** JSON bundle import (with inline anomaly editing, "
        "4-field duplicate detection, and pre-import backup gating) is disabled in Demo Mode. "
        "You can still download a full JSON export of your demo sandbox in the **Export Backup** tab.",
        icon="🔒",
    )
    st.file_uploader(
        "Upload v2.0 / v2.1 JSON file (disabled in Demo Mode)",
        type=["json"],
        disabled=True,
        key="v2_json_uploader_demo_locked",
    )
    st.radio(
        "Import Mode",
        options=[
            "Append (Skip matching records)",
            "Replace All (Reset existing database)",
        ],
        index=0,
        disabled=True,
        key="demo_import_mode_radio_locked",
    )
    st.button(
        "Run Import",
        type="primary",
        disabled=True,
        key="run_v2_import_btn_demo_locked",
    )


def render_transfer_page(
    db_path: str | Path = DEFAULT_DB_PATH,
    is_test_mode: bool = False,
    show_title: bool = True,
    is_demo_mode: bool = False,
) -> None:
    env_label = get_environment_label(is_test_mode, is_demo_mode=is_demo_mode)

    if show_title:
        st.title("Backup, Import & Export")
        st.caption(
            f"Active environment: **{env_label}**. Import v2.0/v2.1 JSON bundles and download filtered backups."
        )

    import_section, export_section = st.tabs(["Import JSON", "Export Backup"])

    with import_section:
        if not is_import_allowed(is_demo_mode):
            _render_demo_locked_import_showcase()
        else:
            uploaded = st.file_uploader(
                "Upload v2.0 JSON file",
                type=["json"],
                key="v2_json_uploader",
            )

            if uploaded is not None:
                file_sig = f"{uploaded.name}:{uploaded.size}"
                if st.session_state.get("transfer_loaded_sig") != file_sig:
                    try:
                        raw_payload = json.loads(uploaded.getvalue().decode("utf-8"))
                    except Exception as exc:
                        st.error(f"Could not parse JSON file: {exc}")
                        return
                    st.session_state["transfer_loaded_sig"] = file_sig
                    st.session_state["transfer_working_payload"] = raw_payload
                    st.session_state["transfer_pre_import_backup_downloaded"] = False

            working_payload: dict[str, Any] | None = st.session_state.get(
                "transfer_working_payload"
            )

            if working_payload is not None:
                mode_label = st.radio(
                    "Import Mode",
                    options=[
                        "Append (Skip matching records)",
                        "Replace All (Reset existing database)",
                    ],
                    index=0,
                    help=(
                        "Append keeps all existing sessions and catches, skipping any catch where "
                        "caught_at, weight_grams, carp_type, and rod all match (unless you deflag it below). "
                        "Replace All clears existing data before importing."
                    ),
                )
                mode = "append" if mode_label.startswith("Append") else "replace"

                if mode == "append":
                    st.info(
                        "**Append Mode:** Existing records are preserved. Any catch matching an existing record "
                        "on **caught_at + weight_grams + carp_type + rod** will be flagged as a duplicate and "
                        "skipped automatically unless you uncheck (deflag) it below."
                    )
                else:
                    st.warning(
                        f"**Replace All Mode ({env_label} Database):** All current sessions, swim stints, and "
                        "catches in this database will be permanently replaced by this JSON file."
                    )

                preview = preview_import_bundle(working_payload, mode=mode, db_path=db_path)
                prepared = preview.prepared

                if prepared.errors:
                    st.error("Validation errors found—fix the JSON before importing:")
                    for err in prepared.errors:
                        st.write(f"- {err}")
                    return

                total_stints = sum(len(s.get("swim_stints", [])) for s in prepared.sessions)
                total_catches = sum(len(s.get("catches", [])) for s in prepared.sessions)

                col1, col2, col3, col4 = st.columns(4)
                col1.metric("Sessions", len(prepared.sessions))
                col2.metric("Swim Stints", total_stints)
                col3.metric("Catches", total_catches)
                col4.metric("Moon Backfilled", prepared.moon_backfilled_count)

                # 1. Pre-import anomaly review & manual editing
                if prepared.anomalies:
                    with st.expander(
                        f"Review & Edit Flagged Anomalies ({len(prepared.anomalies)} found)",
                        expanded=True,
                    ):
                        st.caption(
                            "Inspect suspicious timestamps or 'Unknown Swim' entries below. "
                            "Edit values and click Apply Edits to re-validate before importing."
                        )
                        pending_edits: dict[tuple[str, str, str], str] = {}
                        for idx, flag in enumerate(prepared.anomalies):
                            st.markdown(f"**{idx + 1}.** {flag.message}")
                            current_val = _get_current_value_for_anomaly(working_payload, flag)
                            new_val = st.text_input(
                                f"Edit {flag.entity_type} `{flag.ref_id}` -> `{flag.field_name}`",
                                value=current_val,
                                key=f"anom_{idx}_{flag.entity_type}_{flag.ref_id}_{flag.field_name}",
                            )
                            if new_val != current_val:
                                pending_edits[
                                    (flag.entity_type, flag.ref_id, flag.field_name)
                                ] = new_val

                        if st.button("Apply Edits & Re-validate", key="apply_anomaly_edits_btn"):
                            if pending_edits:
                                st.session_state["transfer_working_payload"] = apply_anomaly_edits(
                                    working_payload, pending_edits
                                )
                                st.rerun()
                            else:
                                st.info("No field changes entered.")

                # 2. Flagged matching catches review & deflagging
                skip_selections: dict[str, bool] = {}
                if mode == "append" and preview.flagged_matches:
                    with st.expander(
                        f"Review Flagged Matching Catches ({len(preview.flagged_matches)} flagged)",
                        expanded=True,
                    ):
                        st.caption(
                            "Matched on caught_at, weight_grams, carp_type, and rod. "
                            "Keep checked to skip duplicate, or uncheck (deflag) to import anyway."
                        )
                        for m_idx, match in enumerate(preview.flagged_matches):
                            c = match.catch
                            label = (
                                f"Skip duplicate `{match.catch_ref}` — {c['caught_at']} | "
                                f"{c['carp_type']} | {c['weight_grams']}g | {c['rod']} rod "
                                f"({match.reason})"
                            )
                            skip_selections[match.catch_ref] = st.checkbox(
                                label,
                                value=True,
                                key=f"flag_match_{m_idx}_{match.catch_ref}",
                            )

                deflagged_refs = resolve_deflagged_refs(skip_selections)

                # 3. Pre-import backup prompt (skipped automatically if DB is 100% empty)
                needs_backup_prompt = should_prompt_pre_import_backup(db_path)
                backup_downloaded = bool(
                    st.session_state.get("transfer_pre_import_backup_downloaded", False)
                )
                skip_backup = False

                if needs_backup_prompt:
                    st.divider()
                    if is_test_mode:
                        st.warning(
                            "**Pre-Import Backup Recommended (Test Backup):** Your **Test** database "
                            "currently contains data. Download a **Test Backup** before importing, "
                            "or opt to skip below."
                        )
                    else:
                        st.warning(
                            "**Pre-Import Backup Recommended (Live Backup):** Your **Live** database "
                            "currently contains data. Download a **Live Backup** before importing to "
                            "protect against messy or failed imports."
                        )

                    backup_json, backup_filename, backup_btn_label = build_pre_import_backup_payload(
                        db_path=db_path,
                        is_test_mode=is_test_mode,
                        is_demo_mode=is_demo_mode,
                    )
                    st.download_button(
                        label=backup_btn_label,
                        data=backup_json,
                        file_name=backup_filename,
                        mime="application/json",
                        on_click=_mark_pre_import_backup_downloaded,
                        key="pre_import_backup_download_btn",
                    )
                    if backup_downloaded:
                        st.success(f"{env_label} backup downloaded. You are ready to run the import.")

                    skip_backup = st.checkbox(
                        "Skip backup / I already have a backup — proceed to import",
                        value=False,
                        key="transfer_skip_pre_import_backup",
                    )

                confirm_replace = True
                if mode == "replace":
                    confirm_replace = st.checkbox(
                        f"I confirm I want to overwrite all existing {env_label} database data.",
                        value=False,
                        key="confirm_replace_all_checkbox",
                    )

                import_enabled = can_execute_import(
                    mode=mode,
                    confirm_replace=confirm_replace,
                    needs_backup_prompt=needs_backup_prompt,
                    backup_downloaded=backup_downloaded,
                    skip_backup=skip_backup,
                    is_demo_mode=is_demo_mode,
                )

                if st.button(
                    "Run Import",
                    type="primary",
                    disabled=not import_enabled,
                    key="run_v2_import_btn",
                ):
                    report = import_v2_bundle(
                        working_payload,
                        mode=mode,
                        deflagged_catch_refs=deflagged_refs,
                        db_path=db_path,
                    )
                    st.session_state["transfer_pre_import_backup_downloaded"] = False
                    st.success(
                        f"Import complete ({env_label} — {report.mode}): "
                        f"{report.sessions_inserted} sessions added ({report.sessions_reused} reused), "
                        f"{report.stints_inserted} stints added, "
                        f"{report.catches_inserted} catches imported "
                        f"({report.deflagged_imported} deflagged), "
                        f"{report.catches_skipped} duplicates skipped, "
                        f"{report.moon_backfilled_count} moon records computed."
                    )

    with export_section:
        st.subheader(f"Export Filtered JSON Backup ({env_label})")
        st.caption(
            "Download a portable v2.1 JSON file to store remotely (iCloud, Google Drive, GitHub). "
            "All notes, bait/rig fields, swim stints, and moon metrics are preserved for re-import."
        )

        lakes, available_sessions = _fetch_export_filter_options(db_path=db_path)

        selected_lake = st.selectbox("Filter by Lake", options=lakes, index=0)

        col_from, col_to = st.columns(2)
        use_from = col_from.checkbox("Filter from start date", value=False)
        from_date = col_from.date_input("From date", disabled=not use_from)

        use_to = col_to.checkbox("Filter up to end date", value=False)
        to_date = col_to.date_input("To date", disabled=not use_to)

        session_label_to_id = {label: sid for sid, label in available_sessions}
        selected_session_labels = st.multiselect(
            "Filter specific sessions (optional)",
            options=list(session_label_to_id.keys()),
        )
        selected_session_ids = [session_label_to_id[lbl] for lbl in selected_session_labels]

        from_iso = datetime.combine(from_date, datetime.min.time()).isoformat() if use_from else None
        to_iso = datetime.combine(to_date, datetime.max.time()).isoformat() if use_to else None

        json_text = export_v2_bundle_json(
            lake_name=None if selected_lake == "All" else selected_lake,
            from_dt=from_iso,
            to_dt=to_iso,
            session_ids=selected_session_ids or None,
            source=build_export_source(is_test_mode, is_demo_mode=is_demo_mode),
            db_path=db_path,
        )
        parsed_preview = json.loads(json_text)
        exp_sessions = len(parsed_preview.get("sessions", []))
        exp_catches = sum(len(s.get("catches", [])) for s in parsed_preview.get("sessions", []))

        st.write(f"Ready to export **{exp_sessions}** sessions and **{exp_catches}** catches.")
        filename = build_backup_filename(is_test_mode=is_test_mode, is_demo_mode=is_demo_mode)
        st.download_button(
            label=f"Download {env_label} JSON Backup",
            data=json_text,
            file_name=filename,
            mime="application/json",
            type="primary",
        )