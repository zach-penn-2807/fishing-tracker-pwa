from __future__ import annotations

import tomllib
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.utils.moon import (
    calculate_moon_details,
    calculate_moonrise_moonset,
    format_moon_label,
)


def test_astral_declared_in_runtime_dependencies() -> None:
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    assert any(dep.startswith("astral") for dep in deps)


def test_moonrise_moonset_returns_iso_utc_strings_for_uk_lake() -> None:
    result = calculate_moonrise_moonset(
        datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        latitude=52.04,
        longitude=-0.76,
    )
    assert set(result.keys()) == {"moonrise_at", "moonset_at"}
    assert result["moonrise_at"] is not None
    assert result["moonset_at"] is not None
    assert result["moonrise_at"].endswith("Z")
    assert result["moonset_at"].endswith("Z")
    # Ensure both strings parse cleanly as ISO-8601 timestamps
    datetime.fromisoformat(result["moonrise_at"])
    datetime.fromisoformat(result["moonset_at"])


def test_moonrise_moonset_accepts_iso_strings_and_bst_offsets() -> None:
    bst = timezone(timedelta(hours=1))
    from_dt = calculate_moonrise_moonset(
        datetime(2026, 7, 10, 23, 30, tzinfo=bst),  # 22:30 UTC same date
        latitude=52.04,
        longitude=-0.76,
    )
    from_str = calculate_moonrise_moonset(
        "2026-07-10T22:30:00Z",
        latitude=52.04,
        longitude=-0.76,
    )
    assert from_dt == from_str


def test_moonrise_moonset_handles_lunar_day_skip_dates_gracefully() -> None:
    """Across a 32-day span, at least one UTC date has no moonrise and one has no moonset."""
    start = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    results = [
        calculate_moonrise_moonset(start + timedelta(days=offset), 52.04, -0.76)
        for offset in range(32)
    ]
    assert any(r["moonrise_at"] is None for r in results)
    assert any(r["moonset_at"] is None for r in results)
    assert any(r["moonrise_at"] is not None and r["moonset_at"] is not None for r in results)


def test_moonrise_moonset_rejects_invalid_coordinates() -> None:
    with pytest.raises(ValueError, match="Latitude"):
        calculate_moonrise_moonset("2026-06-15T12:00:00Z", latitude=91.0, longitude=-0.76)
    with pytest.raises(ValueError, match="Longitude"):
        calculate_moonrise_moonset("2026-06-15T12:00:00Z", latitude=52.04, longitude=-181.0)


def test_existing_moon_details_and_label_unchanged() -> None:
    details = calculate_moon_details(datetime(2026, 6, 15, 12, 0, tzinfo=UTC))
    assert 0.0 <= details["illumination_pct"] <= 100.0
    assert isinstance(details["phase_name"], str)
    assert format_moon_label(50.0, "First Quarter") == "50.0% (First Quarter)"