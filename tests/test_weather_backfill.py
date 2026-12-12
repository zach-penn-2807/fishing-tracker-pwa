from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.db import (
    get_catch_by_id,
    get_catches_missing_environment,
    init_db,
    log_catch,
    start_session,
    upsert_lake_location,
)
from src.utils.weather import backfill_missing_environment


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_get_catches_missing_environment_respects_lunar_skip_date(tmp_path: Path) -> None:
    db_path = tmp_path / "test_missing.db"
    init_db(db_path)
    sid = start_session("Pit 2", "The Point", start_time="2025-05-10T08:00", db_path=db_path)

    # 1. Fully complete catch -> excluded
    log_catch(
        sid, "Pit 2", "The Point", "Mirror", "Left", 10000,
        caught_at="2025-05-10T10:00", db_path=db_path,
        air_pressure_hpa=1015.0, pressure_trend="Rising",
        wind_direction="SW", wind_speed_mph=8.0, temperature_c=16.0,
        moonrise_at="2025-05-10T19:00:00Z", moonset_at="2025-05-10T05:00:00Z",
    )
    # 2. Valid lunar skip date (only moonrise is None) -> excluded
    log_catch(
        sid, "Pit 2", "The Point", "Common", "Middle", 9000,
        caught_at="2025-05-10T11:00", db_path=db_path,
        air_pressure_hpa=1015.0, pressure_trend="Steady",
        wind_direction="W", wind_speed_mph=6.0, temperature_c=17.0,
        moonrise_at=None, moonset_at="2025-05-10T05:00:00Z",
    )
    # 3. Missing weather -> included
    missing_weather_id = log_catch(
        sid, "Pit 2", "The Point", "Mirror", "Right", 11000,
        caught_at="2025-05-10T12:00", db_path=db_path,
    )
    # 4. Has weather, missing BOTH moonrise & moonset -> included
    missing_moon_id = log_catch(
        sid, "Pit 2", "The Point", "Common", "Left", 8500,
        caught_at="2025-05-10T13:00", db_path=db_path,
        air_pressure_hpa=1016.0, pressure_trend="Rising",
        wind_direction="SW", wind_speed_mph=7.0, temperature_c=18.0,
        moonrise_at=None, moonset_at=None,
    )

    missing_ids = [row["id"] for row in get_catches_missing_environment(db_path=db_path)]
    assert missing_ids == [missing_weather_id, missing_moon_id]


def test_backfill_batches_by_lake_and_preserves_tackle_and_photo_key(tmp_path: Path) -> None:
    db_path = tmp_path / "test_backfill.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)

    sid1 = start_session("Pit 2", "The Point", start_time="2025-05-10T06:00", db_path=db_path)
    c1 = log_catch(
        sid1, "Pit 2", "The Point", "Mirror", "Left", 12500,
        caught_at="2025-05-10T12:00", notes="Keep me", db_path=db_path,
        bait="Cell 15mm", rig="Ronnie Rig", photo_key="live/catches/abc.webp",
    )
    c2 = log_catch(
        sid1, "Pit 2", "The Point", "Common", "Right", 9800,
        caught_at="2025-05-12T12:00", db_path=db_path,
    )
    # Lunar-only catch (already has weather) -> zero HTTP calls
    c_moon_only = log_catch(
        sid1, "Pit 2", "The Point", "Mirror", "Middle", 10200,
        caught_at="2025-05-11T12:00", db_path=db_path,
        air_pressure_hpa=1018.0, pressure_trend="Steady",
        wind_direction="S", wind_speed_mph=5.0, temperature_c=17.0,
    )
    # Unconfigured lake -> skipped
    sid2 = start_session("Mystery Lake", "Peg 1", start_time="2025-05-10T06:00", db_path=db_path)
    log_catch(
        sid2, "Mystery Lake", "Peg 1", "Common", "Left", 7500,
        caught_at="2025-05-10T14:00", db_path=db_path,
    )

    api_urls: list[str] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        api_urls.append(req.full_url)
        return _FakeResponse(
            {
                "hourly": {
                    "time": [
                        "2025-05-10T06:00", "2025-05-10T12:00",
                        "2025-05-12T06:00", "2025-05-12T12:00",
                    ],
                    "pressure_msl": [1012.0, 1014.0, 1018.0, 1016.0],
                    "wind_speed_10m": [6.0, 9.0, 8.0, 12.0],
                    "wind_direction_10m": [225.0, 225.0, 90.0, 90.0],
                    "temperature_2m": [14.0, 18.0, 13.0, 15.0],
                }
            }
        )

    report = backfill_missing_environment(
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=fake_opener,
    )

    assert report.total_candidates == 4
    assert report.api_calls == 1  # Both Pit 2 weather catches batched in 1 call!
    assert report.weather_updated == 2
    assert report.moon_updated == 3
    assert report.failed_weather == 0
    assert report.skipped_no_location == 1
    assert report.unconfigured_lakes == ("Mystery Lake",)

    row1 = get_catch_by_id(c1, db_path=db_path)
    assert row1 is not None
    assert row1["air_pressure_hpa"] == 1014.0
    assert row1["pressure_trend"] == "Rising"
    assert row1["wind_direction"] == "SW"
    assert row1["moonrise_at"] is not None
    # Verify protected fields untouched
    assert row1["bait"] == "Cell 15mm"
    assert row1["rig"] == "Ronnie Rig"
    assert row1["photo_key"] == "live/catches/abc.webp"
    assert row1["notes"] == "Keep me"

    row2 = get_catch_by_id(c2, db_path=db_path)
    assert row2 is not None and row2["pressure_trend"] == "Falling"

    row_moon = get_catch_by_id(c_moon_only, db_path=db_path)
    assert row_moon is not None and row_moon["moonrise_at"] is not None


def test_backfill_offline_still_populates_lunar_and_counts_failures(tmp_path: Path) -> None:
    db_path = tmp_path / "test_offline_backfill.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    sid = start_session("Pit 2", "The Point", start_time="2025-05-10T06:00", db_path=db_path)
    cid = log_catch(
        sid, "Pit 2", "The Point", "Mirror", "Left", 11000,
        caught_at="2025-05-10T12:00", db_path=db_path,
    )

    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("offline")

    report = backfill_missing_environment(
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=offline_opener,
    )
    assert report.weather_updated == 0
    assert report.failed_weather == 1
    assert report.moon_updated == 1

    row = get_catch_by_id(cid, db_path=db_path)
    assert row is not None
    assert row["air_pressure_hpa"] is None
    assert row["moonrise_at"] is not None