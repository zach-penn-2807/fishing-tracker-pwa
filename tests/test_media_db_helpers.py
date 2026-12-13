"""Headless unit tests for Step 7 read-only photo_key cascade lookup helpers in db.py."""

from __future__ import annotations

from pathlib import Path

from src.database.db import (
    delete_session,
    delete_swim_stint,
    get_active_session,
    get_photo_keys_for_session,
    get_photo_keys_for_stint,
    init_db,
    log_catch,
    start_session,
    switch_swim,
)


def _setup_multi_stint_session(db_path: Path) -> tuple[int, int, int]:
    init_db(db_path)
    session_id = start_session(
        lake_name="Pit 2",
        starting_swim="The Point",
        start_time="2026-12-10T08:00",
        db_path=db_path,
    )
    active = get_active_session(db_path=db_path)
    assert active is not None and active["active_stint"] is not None
    stint1_id = int(active["active_stint"]["id"])

    stint2_id = switch_swim(
        session_id=session_id,
        new_swim_name="Pads",
        switched_at="2026-12-10T14:00",
        db_path=db_path,
    )
    return session_id, stint1_id, stint2_id


def test_get_photo_keys_for_session_and_stint_scopes_and_cleans(tmp_path: Path) -> None:
    db_path = tmp_path / "test_photos.db"
    session_id, stint1_id, stint2_id = _setup_multi_stint_session(db_path)

    log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=10000,
        caught_at="2026-12-10T09:00",
        swim_stint_id=stint1_id,
        photo_key="test/catches/fish1.webp",
        db_path=db_path,
    )
    log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Common",
        rod="Middle",
        weight_grams=8500,
        caught_at="2026-12-10T10:00",
        swim_stint_id=stint1_id,
        photo_key=None,
        db_path=db_path,
    )
    log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="Pads",
        carp_type="Mirror",
        rod="Right",
        weight_grams=12500,
        caught_at="2026-12-10T15:00",
        swim_stint_id=stint2_id,
        photo_key="  test/catches/fish2.webp  ",
        db_path=db_path,
    )
    # Blank string should be normalized to None and ignored
    log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="Pads",
        carp_type="Common",
        rod="Left",
        weight_grams=7000,
        caught_at="2026-12-10T16:00",
        swim_stint_id=stint2_id,
        photo_key="   ",
        db_path=db_path,
    )

    assert get_photo_keys_for_stint(stint1_id, db_path=db_path) == ["test/catches/fish1.webp"]
    assert get_photo_keys_for_stint(stint2_id, db_path=db_path) == ["test/catches/fish2.webp"]
    assert get_photo_keys_for_session(session_id, db_path=db_path) == [
        "test/catches/fish1.webp",
        "test/catches/fish2.webp",
    ]


def test_get_photo_keys_deduplicates_and_handles_empty_sessions(tmp_path: Path) -> None:
    db_path = tmp_path / "test_dedupe.db"
    session_id, stint1_id, stint2_id = _setup_multi_stint_session(db_path)

    # Empty session/stint returns empty list
    assert get_photo_keys_for_session(session_id, db_path=db_path) == []
    assert get_photo_keys_for_stint(stint1_id, db_path=db_path) == []

    # Duplicate photo_key across two catches is returned once
    for ts in ("2026-12-10T09:00", "2026-12-10T09:30"):
        log_catch(
            session_id=session_id,
            lake_name="Pit 2",
            swim_name="The Point",
            carp_type="Mirror",
            rod="Left",
            weight_grams=9000,
            caught_at=ts,
            swim_stint_id=stint1_id,
            photo_key="test/catches/shared.webp",
            db_path=db_path,
        )

    assert get_photo_keys_for_stint(stint1_id, db_path=db_path) == ["test/catches/shared.webp"]
    assert get_photo_keys_for_session(session_id, db_path=db_path) == ["test/catches/shared.webp"]
    assert get_photo_keys_for_stint(stint2_id, db_path=db_path) == []


def test_pre_delete_lookup_supports_stint_and_session_cascade_cleanup(tmp_path: Path) -> None:
    db_path = tmp_path / "test_cascade.db"
    session_id, stint1_id, stint2_id = _setup_multi_stint_session(db_path)

    log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11000,
        caught_at="2026-12-10T09:00",
        swim_stint_id=stint1_id,
        photo_key="test/catches/stint1.webp",
        db_path=db_path,
    )
    log_catch(
        session_id=session_id,
        lake_name="Pit 2",
        swim_name="Pads",
        carp_type="Common",
        rod="Right",
        weight_grams=13000,
        caught_at="2026-12-10T15:00",
        swim_stint_id=stint2_id,
        photo_key="test/catches/stint2.webp",
        db_path=db_path,
    )

    # Deleting stint 2 leaves stint 1's photo_key intact
    stint2_keys = get_photo_keys_for_stint(stint2_id, db_path=db_path)
    assert stint2_keys == ["test/catches/stint2.webp"]
    delete_swim_stint(stint2_id, db_path=db_path)
    assert get_photo_keys_for_session(session_id, db_path=db_path) == ["test/catches/stint1.webp"]

    # Deleting the whole session collects the remaining photo_key before cascade delete
    remaining_keys = get_photo_keys_for_session(session_id, db_path=db_path)
    assert remaining_keys == ["test/catches/stint1.webp"]
    delete_session(session_id, db_path=db_path)
    assert get_photo_keys_for_session(session_id, db_path=db_path) == []