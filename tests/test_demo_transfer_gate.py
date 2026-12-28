"""Headless unit tests for Transfer Page Demo Mode showcase and import lockout."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.database.demo_sandbox import provision_demo_sandbox
from src.database.env import build_backup_filename
from src.database.transfer_db import export_v2_bundle_json
from src.services.transfer_service import (
    build_export_source,
    build_pre_import_backup_payload,
    can_execute_import,
    is_import_allowed,
)


def test_is_import_allowed_blocks_demo_mode_only() -> None:
    assert is_import_allowed(is_demo_mode=False) is True
    assert is_import_allowed(is_demo_mode=True) is False


def test_can_execute_import_always_false_in_demo_mode() -> None:
    # Even with all confirmations satisfied, Demo Mode strictly blocks import execution
    assert (
        can_execute_import(
            mode="append",
            confirm_replace=True,
            needs_backup_prompt=False,
            backup_downloaded=True,
            skip_backup=True,
            is_demo_mode=True,
        )
        is False
    )
    assert (
        can_execute_import(
            mode="replace",
            confirm_replace=True,
            needs_backup_prompt=True,
            backup_downloaded=True,
            skip_backup=False,
            is_demo_mode=True,
        )
        is False
    )

    # Normal Live/Test gating remains intact
    assert (
        can_execute_import(
            mode="append",
            confirm_replace=False,
            needs_backup_prompt=False,
            backup_downloaded=False,
            skip_backup=False,
            is_demo_mode=False,
        )
        is True
    )


def test_build_export_source_distinguishes_live_test_and_demo() -> None:
    assert build_export_source(False, is_demo_mode=False) == "fishing_tracker_pwa_v2"
    assert build_export_source(True, is_demo_mode=False) == "fishing_tracker_pwa_v2_test_export"
    assert build_export_source(False, is_demo_mode=True) == "fishing_tracker_pwa_v2_demo_export"
    assert build_export_source(True, is_demo_mode=True) == "fishing_tracker_pwa_v2_demo_export"


def test_demo_sandbox_export_produces_valid_demo_labelled_json(tmp_path: Path) -> None:
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    state: dict[str, object] = {}

    demo_db = provision_demo_sandbox(
        state,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=2,
        rng_seed=42,
    )

    json_text = export_v2_bundle_json(
        source=build_export_source(False, is_demo_mode=True),
        db_path=demo_db,
    )
    parsed = json.loads(json_text)
    assert parsed["source"] == "fishing_tracker_pwa_v2_demo_export"
    assert len(parsed["sessions"]) == 2

    ts = datetime(2026, 12, 9, 16, 0, 0, tzinfo=UTC)
    filename = build_backup_filename(is_test_mode=False, now=ts, is_demo_mode=True)
    assert filename == "fishing_demo_backup_20261209_160000.json"

    _, pre_filename, btn_label = build_pre_import_backup_payload(
        db_path=demo_db,
        is_test_mode=False,
        now=ts,
        is_demo_mode=True,
    )
    assert pre_filename == "fishing_demo_backup_20261209_160000.json"
    assert btn_label == "Download Demo Backup (Recommended)"