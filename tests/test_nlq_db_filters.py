"""Headless unit tests for Step 10 dependencies and extended db.query_catches() filters."""

from __future__ import annotations

import tomllib
from pathlib import Path

from src.database.db import init_db, log_catch, query_catches, start_session


def _seed_filter_fixture(db_path: Path) -> None:
    """Create a small multi-lake, multi-condition fixture for filter verification."""
    init_db(db_path, force=True)
    s1 = start_session("Pit 2", "The Point", start_time="2026-05-10T18:00:00Z", db_path=db_path)
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Mirror",
        "Left",
        9072,  # Exact 20 lb 0 oz
        caught_at="2026-05-11T04:15:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Ronnie Rig",
        pressure_trend="Falling",
        wind_direction="SW",
    )
    log_catch(
        s1,
        "Pit 2",
        "The Point",
        "Common",
        "Right",
        11340,  # 25 lb 0 oz
        caught_at="2026-05-31T23:45:00Z",
        db_path=db_path,
        bait="Wafer",
        rig="Blowback",
        pressure_trend="Rising",
        wind_direction="NE",
    )

    s2 = start_session("North Lake", "Willows", start_time="2026-06-05T10:00:00Z", db_path=db_path)
    log_catch(
        s2,
        "North Lake",
        "Willows",
        "Mirror",
        "Middle",
        6804,  # 15 lb 0 oz
        caught_at="2026-06-05T14:30:00Z",
        db_path=db_path,
        bait="Mainline Cell 15mm",
        rig="Spinner Rig",
        pressure_trend=None,
        wind_direction=None,
    )


def test_nlq_dependencies_declared_in_pyproject() -> None:
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    assert any(dep.startswith("google-genai") for dep in deps)
    assert any(dep.startswith("pydantic") for dep in deps)


def test_query_catches_filters_by_pressure_trend_and_wind_case_insensitively(tmp_path: Path) -> None:
    db_path = tmp_path / "nlq_filters.db"
    _seed_filter_fixture(db_path)

    falling = query_catches(db_path=db_path, pressure_trend=" falling ")
    assert len(falling) == 1
    assert falling[0]["weight_grams"] == 9072

    ne_wind = query_catches(db_path=db_path, wind_direction="ne")
    assert len(ne_wind) == 1
    assert ne_wind[0]["carp_type"] == "Common"


def test_query_catches_date_bounds_include_full_end_calendar_day(tmp_path: Path) -> None:
    db_path = tmp_path / "nlq_dates.db"
    _seed_filter_fixture(db_path)

    may_catches = query_catches(
        db_path=db_path,
        date_from="2026-05-01",
        date_to="2026-05-31",
    )
    assert len(may_catches) == 2
    assert all(c["caught_at"].startswith("2026-05-") for c in may_catches)

    june_onward = query_catches(db_path=db_path, date_from="2026-06-01")
    assert len(june_onward) == 1
    assert june_onward[0]["lake_name"] == "North Lake"


def test_query_catches_strict_vs_inclusive_weight_thresholds(tmp_path: Path) -> None:
    db_path = tmp_path / "nlq_weights.db"
    _seed_filter_fixture(db_path)

    strict_over_20 = query_catches(db_path=db_path, min_grams=9072)
    assert [c["weight_grams"] for c in strict_over_20] == [11340]

    inclusive_20_plus = query_catches(db_path=db_path, min_grams=9072, inclusive_weight=True)
    assert sorted(c["weight_grams"] for c in inclusive_20_plus) == [9072, 11340]

    inclusive_up_to_20 = query_catches(db_path=db_path, max_grams=9072, inclusive_weight=True)
    assert sorted(c["weight_grams"] for c in inclusive_up_to_20) == [6804, 9072]


def test_query_catches_compound_case_insensitive_and_blank_noop(tmp_path: Path) -> None:
    db_path = tmp_path / "nlq_compound.db"
    _seed_filter_fixture(db_path)

    matched = query_catches(
        lake_name="pit 2",
        swim_name="the point",
        carp_type="Mirror",
        min_grams=9072,
        db_path=db_path,
        bait="mainline cell 15mm",
        pressure_trend="FALLING",
        wind_direction="sw",
        date_from="2026-05-01",
        date_to="2026-05-31",
        inclusive_weight=True,
    )
    assert len(matched) == 1
    assert matched[0]["rod"] == "Left"

    all_rows = query_catches(
        lake_name="   ",
        swim_name="",
        db_path=db_path,
        pressure_trend="  ",
        wind_direction="",
        date_from=" ",
        date_to="",
    )
    assert len(all_rows) == 3