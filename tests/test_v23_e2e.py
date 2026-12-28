"""End-to-end headless verification for V2.3 Test Mode, Dev Tools & Pre-Import Backups."""

from __future__ import annotations

import json
from pathlib import Path

from src.database.db import (
    clear_test_database,
    get_active_session,
    get_all_sessions,
    init_db,
    log_catch,
    query_catches,
    start_session,
)
from src.database.env import is_database_empty
from src.database.transfer_db import import_v2_bundle
from src.services.app_service import TEST_MODE_STATE_KEY, clear_environment_transient_state
from src.services.transfer_service import (
    build_pre_import_backup_payload,
    can_execute_import,
    should_prompt_pre_import_backup,
)
from src.utils.seeder import generate_demo_bundle, seed_test_database


def test_v23_full_lifecycle_live_vs_test_and_pre_import_backup(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"

    init_db(live_db)
    init_db(test_db)

    # 1. Populate Live DB with 1 real session + catch
    live_sid = start_session("Pit 2", "The Point", "2026-05-10T18:00", db_path=live_db)
    log_catch(
        session_id=live_sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=14200,
        caught_at="2026-05-10T22:30",
        db_path=live_db,
    )

    # 2. Test DB starts empty -> pre-import backup prompt is skipped
    assert is_database_empty(test_db) is True
    assert should_prompt_pre_import_backup(test_db) is False
    assert should_prompt_pre_import_backup(live_db) is True

    # 3. Seed Test DB -> closed historical sessions only, Live DB untouched
    seed_report = seed_test_database(
        db_path=test_db, live_db_path=live_db, session_count=4, rng_seed=77
    )
    assert seed_report.sessions_inserted == 4
    assert get_active_session(db_path=test_db) is None
    assert len(get_all_sessions(db_path=live_db)) == 1

    # 4. Test DB is now non-empty -> pre-import backup prompt activates with Test labels
    assert should_prompt_pre_import_backup(test_db) is True
    assert can_execute_import("append", True, True, False, False) is False

    backup_json, backup_filename, backup_label = build_pre_import_backup_payload(
        db_path=test_db, is_test_mode=True
    )
    assert backup_filename.startswith("fishing_test_backup_")
    assert "Test Backup" in backup_label
    assert len(json.loads(backup_json)["sessions"]) == 4

    # Downloading backup unlocks import
    assert can_execute_import("append", True, True, True, False) is True
    extra_bundle = generate_demo_bundle(session_count=2, rng_seed=88)
    import_v2_bundle(extra_bundle, mode="append", db_path=test_db)
    assert len(get_all_sessions(db_path=test_db)) == 6

    # 5. Switching modes clears transient keys including pending_catch_mismatch
    session_state = {
        TEST_MODE_STATE_KEY: False,
        "pending_catch_mismatch": {"chosen_swim": "The Point"},
        "transfer_working_payload": extra_bundle,
        "transfer_pre_import_backup_downloaded": True,
    }
    clear_environment_transient_state(session_state)
    assert list(session_state.keys()) == [TEST_MODE_STATE_KEY]

    # 6. Clear Test DB -> Test is empty again, Live still has its exact 1 session & 1 catch
    clear_test_database(db_path=test_db, live_db_path=live_db)
    assert is_database_empty(test_db) is True
    assert len(get_all_sessions(db_path=live_db)) == 1
    assert len(query_catches(db_path=live_db)) == 1