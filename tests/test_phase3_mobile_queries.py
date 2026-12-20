"""Headless unit tests for Frontend Migration Phase 3 (mobile queries, structured payloads & dates)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.database.db import (
    count_catches,
    count_sessions,
    end_session,
    get_all_sessions,
    init_db,
    log_catch,
    query_catches,
    start_session,
    switch_swim,
)


def _seed_mobile_query_fixture(db_path: Path) -> dict[str, int]:
    """Create 3 sessions across 2 lakes with multi-stint, photo, blank, and weight variety."""
    init_db(db_path, force=True)

    # Session 1 (Pit 2, oldest): 3 stints across 2 distinct swims (Point -> Willows -> Point), 3 catches, 2 photos
    s1 = start_session("Pit 2", "The Point", start_time="2026-05-01T18:00", db_path=db_path)
    switch_swim(s1, "Willows", switched_at="2026-05-02T08:00", db_path=db_path)
    switch_swim(s1, "The Point", switched_at="2026-05-02T14:00", db_path=db_path)
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        13608,
        caught_at="2026-05-01T21:00",
        db_path=db_path,
        photo_key="live/catches/p1.webp",
    )
    log_catch(
        s1,
        "Pit 2",
        "Willows",
        "Common",
        "Middle",
        9072,
        caught_at="2026-05-02T09:30",
        db_path=db_path,
        photo_key="   ",  # Blank whitespace should NOT count as a photo
    )
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Right",
        15876,
        caught_at="2026-05-02T16:15",
        db_path=db_path,
        photo_key="live/catches/p2.webp",
    )
    end_session(s1, end_time="2026-05-02T18:00", db_path=db_path)

    # Session 2 (Pit 2, middle): blank session, 1 swim stint, 0 catches
    s2 = start_session("Pit 2", "Reeds", start_time="2026-05-10T07:00", db_path=db_path)
    end_session(s2, end_time="2026-05-10T17:00", db_path=db_path)

    # Session 3 (North Lake, newest): 1 stint, 1 catch with no photo
    s3 = start_session("North Lake", "Bay", start_time="2026-05-20T06:00", db_path=db_path)
    log_catch(
        s3,
        "North Lake",
        "Bay",
        "Common",
        "Left",
        11340,
        caught_at="2026-05-20T11:00",
        db_path=db_path,
        photo_key=None,
    )
    end_session(s3, end_time="2026-05-20T18:00", db_path=db_path)

    return {"s1": s1, "s2": s2, "s3": s3}


def test_get_all_sessions_enriched_projections_and_pagination(tmp_path: Path) -> None:
    db_path = tmp_path / "sessions_proj.db"
    ids = _seed_mobile_query_fixture(db_path)

    # Full list newest first, verifying zero Cartesian inflation across 3 stints x 3 catches
    all_sessions = get_all_sessions(db_path=db_path)
    assert [s["id"] for s in all_sessions] == [ids["s3"], ids["s2"], ids["s1"]]
    assert count_sessions(db_path=db_path) == 3

    s3, s2, s1 = all_sessions

    # Session 1: 3 catches, 2 Mirror, 1 Common, PB 15876g, 2 real photos, 2 distinct swims (not 3 stints)
    assert s1["total_catches"] == 3
    assert s1["mirror_count"] == 2
    assert s1["common_count"] == 1
    assert s1["pb_weight_grams"] == 15876
    assert s1["photo_count"] == 2
    assert s1["swims_fished"] == 2

    # Session 2: blank session -> integer 0 counts and pb_weight_grams=None
    assert s2["total_catches"] == 0
    assert s2["mirror_count"] == 0
    assert s2["common_count"] == 0
    assert s2["pb_weight_grams"] is None
    assert s2["photo_count"] == 0
    assert s2["swims_fished"] == 1

    # Session 3: 1 catch, no photo
    assert s3["total_catches"] == 1
    assert s3["pb_weight_grams"] == 11340
    assert s3["photo_count"] == 0
    assert s3["swims_fished"] == 1

    # Case-insensitive lake_name filter + count_sessions parity
    pit2_sessions = get_all_sessions(db_path=db_path, lake_name="  pit 2 ")
    assert [s["id"] for s in pit2_sessions] == [ids["s2"], ids["s1"]]
    assert count_sessions(lake_name="pit 2", db_path=db_path) == 2

    # Pagination (limit/offset + offset without limit)
    page1 = get_all_sessions(db_path=db_path, limit=2, offset=0)
    page2 = get_all_sessions(db_path=db_path, limit=2, offset=2)
    tail = get_all_sessions(db_path=db_path, offset=1)
    assert [s["id"] for s in page1] == [ids["s3"], ids["s2"]]
    assert [s["id"] for s in page2] == [ids["s1"]]
    assert [s["id"] for s in tail] == [ids["s2"], ids["s1"]]

    # Validation guards
    with pytest.raises(ValueError, match="limit"):
        get_all_sessions(db_path=db_path, limit=-1)
    with pytest.raises(ValueError, match="offset"):
        get_all_sessions(db_path=db_path, offset=-1)
    with pytest.raises(ValueError, match="limit"):
        get_all_sessions(db_path=db_path, limit=True)  # type: ignore[arg-type]


def test_query_catches_has_photo_sorting_pagination_and_count(tmp_path: Path) -> None:
    db_path = tmp_path / "catches_proj.db"
    _seed_mobile_query_fixture(db_path)

    # Photo gallery filter (True / False / None) + matching count_catches
    with_photos = query_catches(db_path=db_path, has_photo=True, sort_by="weight_desc")
    assert [c["weight_grams"] for c in with_photos] == [15876, 13608]
    assert count_catches(db_path=db_path, has_photo=True) == 2

    without_photos = query_catches(db_path=db_path, has_photo=False, sort_by="caught_at_asc")
    assert [c["weight_grams"] for c in without_photos] == [9072, 11340]
    assert count_catches(db_path=db_path, has_photo=False) == 2

    # Sorting: caught_at_desc (default), caught_at_asc, weight_desc
    desc = query_catches(db_path=db_path)
    asc = query_catches(db_path=db_path, sort_by="caught_at_asc")
    heaviest = query_catches(db_path=db_path, sort_by="weight_desc")
    assert [c["weight_grams"] for c in desc] == [11340, 15876, 9072, 13608]
    assert [c["weight_grams"] for c in asc] == [13608, 9072, 15876, 11340]
    assert [c["weight_grams"] for c in heaviest] == [15876, 13608, 11340, 9072]

    # Pagination on top heaviest catches
    top_2 = query_catches(db_path=db_path, sort_by="weight_desc", limit=2, offset=0)
    next_2 = query_catches(db_path=db_path, sort_by="weight_desc", limit=2, offset=2)
    assert [c["weight_grams"] for c in top_2] == [15876, 13608]
    assert [c["weight_grams"] for c in next_2] == [11340, 9072]
    assert count_catches(db_path=db_path) == 4
    assert count_catches(db_path=db_path, lake_name="pit 2", min_grams=10000, inclusive_weight=True) == 2

    # Invalid sort_by / negative pagination
    with pytest.raises(ValueError, match="sort_by"):
        query_catches(db_path=db_path, sort_by="invalid_col")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="limit"):
        query_catches(db_path=db_path, limit=-5)
    with pytest.raises(ValueError, match="offset"):
        query_catches(db_path=db_path, offset=-1)
