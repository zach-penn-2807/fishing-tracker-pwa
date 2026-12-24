"""Pure headless JSON import/export, anomaly editing, duplicate deflagging, and backup gating service.

Zero Streamlit or src.ui imports — shared by the Streamlit compatibility UI and future FastAPI routers.
"""

from __future__ import annotations

import copy
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from src.database.env import (
    LIVE_DB_PATH,
    build_backup_filename,
    get_environment_label,
    is_database_empty,
)
from src.database.transfer_db import (
    DEFAULT_DB_PATH,
    connect_db,
    export_v2_bundle_json,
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


def should_prompt_pre_import_backup(
    db_path: str | Path,
    *,
    live_db_path: str | Path = LIVE_DB_PATH,
) -> bool:
    """Return True if the target database has any data and should prompt for a backup."""
    return not is_database_empty(db_path, live_db_path=live_db_path)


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
    """Pure gate deciding whether an import execution is allowed."""
    if is_demo_mode:
        return False
    if mode == "replace" and not confirm_replace:
        return False
    if needs_backup_prompt and not (backup_downloaded or skip_backup):
        return False
    return True


def get_current_value_for_anomaly(payload: dict[str, Any], flag: AnomalyFlag) -> str:
    """Read the current string value targeted by an AnomalyFlag from a working bundle."""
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


def fetch_export_filter_options(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[list[str], list[tuple[int, str]]]:
    """Return `(lakes, sessions)` options for filtered JSON backup export."""
    with closing(connect_db(db_path)) as conn:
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
