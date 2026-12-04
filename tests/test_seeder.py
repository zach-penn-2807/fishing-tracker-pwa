"""Unit tests for the randomised demo data seeder."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.database.db import (
    get_active_session,
    get_all_sessions,
    init_db,
    query_catches,
    start_session,
)
from src.utils.seeder import generate_demo_bundle, seed_test_database
from src.utils.transfer import prepare_import_bundle


def test_generate_demo_bundle_is_valid_v2_and_closed_only() -> None:
    bundle = generate_demo_bundle(session_count=6, rng_seed=42)
    prepared = prepare_import_bundle(bundle)

    assert prepared.errors == []
    assert len(bundle["sessions"]) == 6

    for sess in bundle["sessions"]:
        assert sess["end_time"] is not None
        assert sess["start_time"] < sess["end_time"]
        assert len(sess["swim_stints"]) >= 1

        for stint in sess["swim_stints"]:
            assert stint["ended_at"] is not None
            assert stint["started_at"] < stint["ended_at"]

        for catch in sess["catches"]:
            assert isinstance(catch["weight_grams"], int)
            assert catch["weight_grams"] > 0
            assert catch["carp_type"] in {"Mirror", "Common"}
            assert catch["rod"] in {"Left", "Middle", "Right"}
            assert catch["moon_phase"] != "Unknown"
            assert 0.0 <= catch["moon_illumination_pct"] <= 100.0


def test_seed_test_database_replaces_existing_test_data(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    init_db(live_db)
    init_db(test_db)

    # Put a custom session in Test DB first
    start_session("Old Test Lake", "Old Peg", "2026-01-01T10:00", db_path=test_db)
    assert get_active_session(db_path=test_db) is not None

    # Seed with 5 sessions (replace mode)
    report1 = seed_test_database(
        db_path=test_db, live_db_path=live_db, session_count=5, rng_seed=101
    )
    assert report1.mode == "replace"
    assert report1.sessions_inserted == 5
    assert len(get_all_sessions(db_path=test_db)) == 5
    assert get_active_session(db_path=test_db) is None
    assert len(query_catches(db_path=test_db)) > 0

    # Reseed with 3 sessions — should replace, not append
    report2 = seed_test_database(
        db_path=test_db, live_db_path=live_db, session_count=3, rng_seed=202
    )
    assert report2.sessions_inserted == 3
    assert len(get_all_sessions(db_path=test_db)) == 3


def test_seed_test_database_refuses_live_db(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    init_db(live_db)
    start_session("Pit 2", "The Point", "2026-06-01T18:00", db_path=live_db)

    with pytest.raises(ValueError, match="live database"):
        seed_test_database(db_path=live_db, live_db_path=live_db, session_count=4)

    assert len(get_all_sessions(db_path=live_db)) == 1