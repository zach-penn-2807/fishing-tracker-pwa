from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from src.database.env import (
    build_backup_filename,
    get_environment_label,
)
from src.database.transfer_db import (
    DEFAULT_DB_PATH,
    export_v2_bundle_json,
    import_v2_bundle,
    preview_import_bundle,
)
from src.services.transfer_service import (
    apply_anomaly_edits,
    build_export_source,
    build_pre_import_backup_payload,
    can_execute_import,
    fetch_export_filter_options,
    get_current_value_for_anomaly,
    is_import_allowed,
    resolve_deflagged_refs,
    should_prompt_pre_import_backup,
)

# Backwards-compatible private aliases for existing callers/tests
_get_current_value_for_anomaly = get_current_value_for_anomaly
_fetch_export_filter_options = fetch_export_filter_options


def _mark_pre_import_backup_downloaded() -> None:
    st.session_state["transfer_pre_import_backup_downloaded"] = True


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