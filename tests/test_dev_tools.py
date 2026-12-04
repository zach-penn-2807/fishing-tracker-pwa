"""Unit tests for Dev Tools state-bleed prevention and modular section registry."""

from __future__ import annotations

from src.ui.dev_tools_page import (
    DEV_TOOLS_SECTIONS,
    TEST_MODE_STATE_KEY,
    clear_environment_transient_state,
)


def test_clear_environment_transient_state_prevents_bleed() -> None:
    fake_state = {
        TEST_MODE_STATE_KEY: True,
        "unrelated_ui_pref": "metric",
        "v2_json_uploader": "uploaded_file_obj",
        "transfer_loaded_sig": "demo.json:1024",
        "transfer_working_payload": {"sessions": []},
        "transfer_pre_import_backup_downloaded": True,
        "transfer_skip_pre_import_backup": False,
        "confirm_replace_all_checkbox": True,
        "anom_0_session_sess_001_start_time": "2026-05-10T18:00",
        "flag_match_0_sess_001_catch_01": True,
    }

    removed = clear_environment_transient_state(fake_state)

    assert TEST_MODE_STATE_KEY in fake_state
    assert fake_state[TEST_MODE_STATE_KEY] is True
    assert fake_state["unrelated_ui_pref"] == "metric"
    assert len(fake_state) == 2

    assert "v2_json_uploader" in removed
    assert "transfer_working_payload" in removed
    assert "transfer_pre_import_backup_downloaded" in removed
    assert "anom_0_session_sess_001_start_time" in removed
    assert "flag_match_0_sess_001_catch_01" in removed


def test_dev_tools_sections_registry_is_extensible() -> None:
    labels = [label for label, _ in DEV_TOOLS_SECTIONS]
    assert "Environment & Test Data" in labels
    assert "Backup & Import/Export" in labels
    assert all(callable(fn) for _, fn in DEV_TOOLS_SECTIONS)