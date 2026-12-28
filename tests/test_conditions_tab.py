from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.database.db import init_db, start_session, upsert_lake_location
from src.services.lake_service import (
    build_conditions_lake_options,
    format_lunar_time_utc,
    format_slider_day_label,
    load_lake_conditions_report,
)
from src.utils.weather import clear_weather_cache


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _build_22_day_payload(anchor_utc: datetime) -> dict[str, Any]:
    """Generate a synthetic 22-day Open-Meteo hourly payload around anchor_utc."""
    start = (anchor_utc - timedelta(days=14)).replace(minute=0, second=0, microsecond=0)
    total_hours = 22 * 24
    times: list[str] = []
    pressures: list[float] = []
    wind_speeds: list[float] = []
    wind_dirs: list[float] = []
    temps: list[float] = []

    for h in range(total_hours):
        dt = start + timedelta(hours=h)
        times.append(dt.strftime("%Y-%m-%dT%H:00"))
        pressures.append(1018.0 + (h % 6) * 0.4)
        wind_speeds.append(8.0)
        wind_dirs.append(225.0)
        temps.append(18.5)

    return {
        "hourly": {
            "time": times,
            "pressure_msl": pressures,
            "wind_speed_10m": wind_speeds,
            "wind_direction_10m": wind_dirs,
            "temperature_2m": temps,
        }
    }


def test_build_conditions_lake_options_merges_and_dedupes(tmp_path: Path) -> None:
    db_path = tmp_path / "cond_lakes.db"
    init_db(db_path)
    start_session("Pit 2", "The Point", start_time="2026-06-10T08:00", db_path=db_path)
    upsert_lake_location("pit 2", 52.04, -0.76, db_path=db_path)
    upsert_lake_location("Bluebell Lake", 52.50, -0.40, db_path=db_path)

    options = build_conditions_lake_options(db_path=db_path)
    assert len(options) == 2
    assert options[0] == "Bluebell Lake"
    assert options[1].casefold() == "pit 2"


def test_format_slider_day_label_and_lunar_time() -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    assert format_slider_day_label(0, now=now) == "Today (Now — Mon 15 Jun)"
    assert format_slider_day_label(1, now=now) == "+1 day (Tue 16 Jun)"
    assert format_slider_day_label(-3, now=now) == "-3 days (Fri 12 Jun)"

    assert format_lunar_time_utc("2026-06-15T04:22:00Z") == "04:22 UTC"
    assert format_lunar_time_utc(None) == "None today"


def test_load_lake_conditions_report_slider_uses_single_cached_call(tmp_path: Path) -> None:
    clear_weather_cache()
    db_path = tmp_path / "cond_slider.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)

    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    calls = 0

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(_build_22_day_payload(now))

    # Unconfigured lake -> zero API calls
    loc_none, rep_none = load_lake_conditions_report(
        "Missing Lake", day_offset=0, db_path=db_path, now=now, opener=fake_opener
    )
    assert loc_none is None and rep_none is None
    assert calls == 0

    # Scrubbing -7, 0, +5 days hits the 15-min cache -> 1 API call total!
    for offset in (-7, 0, 5):
        loc, report = load_lake_conditions_report(
            "Pit 2", day_offset=offset, db_path=db_path, now=now, opener=fake_opener
        )
        assert loc is not None and report is not None
        assert report.weather_available is True
        assert report.spawning.likelihood in {"Low", "Moderate", "High", "Peak"}
    assert calls == 1


def test_load_lake_conditions_report_offline_fallback(tmp_path: Path) -> None:
    clear_weather_cache()
    db_path = tmp_path / "cond_offline.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)

    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("offline")

    loc, report = load_lake_conditions_report(
        "Pit 2",
        day_offset=0,
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=offline_opener,
    )
    assert loc is not None and report is not None
    assert report.weather_available is False
    assert report.spawning.likelihood == "Unavailable (Offline)"
    assert 0.0 <= report.moon_illumination_pct <= 100.0