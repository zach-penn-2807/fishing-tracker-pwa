"""Unit tests for pre-import backup gating and Live vs. Test backup payload generation."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from src.database.db import init_db, start_session
from src.ui.transfer_page import (
    build_pre_import_backup_payload,
    can_execute_import,
    should_prompt_pre_import_backup,
)


def test_should_prompt_pre_import_backup_skips_when_empty(tmp_path: Path) -> None:
    db_path = tmp_path / "fishing_test.db"

    # Missing DB file -> skip prompt
    assert should_prompt_pre_import_backup(db_path) is False

    # Initialized empty schema -> skip prompt
    init_db(db_path)
    assert should_prompt_pre_import_backup(db_path) is False

    # Once any data exists -> prompt required
    start_session("Pit 2", "The Point", "2026-06-01T18:00", db_path=db_path)
    assert should_prompt_pre_import_backup(db_path) is True


def test_build_pre_import_backup_payload_labels_live_and_test(tmp_path: Path) -> None:
    db_path = tmp_path / "fishing_test.db"
    init_db(db_path)
    start_session("Demo Lake", "Willow Peg", "2026-06-01T18:00", db_path=db_path)

    fixed_now = datetime(2026, 12, 4, 20, 15, 0, tzinfo=timezone.utc)

    live_json, live_file, live_label = build_pre_import_backup_payload(
        db_path=db_path, is_test_mode=False, now=fixed_now
    )
    assert live_file == "fishing_live_backup_20261204_201500.json"
    assert "Live Backup" in live_label
    live_data = json.loads(live_json)
    assert live_data["source"] == "fishing_tracker_pwa_v2_live_backup"
    assert len(live_data["sessions"]) == 1

    test_json, test_file, test_label = build_pre_import_backup_payload(
        db_path=db_path, is_test_mode=True, now=fixed_now
    )
    assert test_file == "fishing_test_backup_20261204_201500.json"
    assert "Test Backup" in test_label
    test_data = json.loads(test_json)
    assert test_data["source"] == "fishing_tracker_pwa_v2_test_backup"
    assert len(test_data["sessions"]) == 1


def test_can_execute_import_gate_matrix() -> None:
    # Empty DB: no backup prompt needed
    assert can_execute_import("append", True, False, False, False) is True
    assert can_execute_import("replace", False, False, False, False) is False
    assert can_execute_import("replace", True, False, False, False) is True

    # Non-empty DB: blocked until backup downloaded OR explicitly skipped
    assert can_execute_import("append", True, True, False, False) is False
    assert can_execute_import("append", True, True, True, False) is True
    assert can_execute_import("append", True, True, False, True) is True

    # Non-empty DB + replace mode: requires BOTH replace confirmation AND backup/skip
    assert can_execute_import("replace", False, True, True, False) is False
    assert can_execute_import("replace", True, True, False, False) is False
    assert can_execute_import("replace", True, True, True, False) is True
    assert can_execute_import("replace", True, True, False, True) is True