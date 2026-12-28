from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.db import (
    get_catch_by_id,
    init_db,
    log_catch,
    start_session,
    update_catch,
    upsert_lake_location,
)
from src.services.catch_service import (
    format_weather_caption,
    resolve_environment_for_catch_edit,
    resolve_environment_for_new_catch,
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


def test_format_weather_caption_full_partial_and_empty() -> None:
    assert format_weather_caption({}) is None
    assert (
        format_weather_caption(
            {
                "air_pressure_hpa": 1014.2,
                "pressure_trend": "Falling",
                "wind_direction": "SW",
                "wind_speed_mph": 12.0,
                "temperature_c": 16.5,
            }
        )
        == "1014.2 hPa (Falling) • Wind: SW 12.0 mph • 16.5°C"
    )
    assert format_weather_caption({"air_pressure_hpa": 1018.0}) == "1018.0 hPa"


def test_resolve_environment_for_new_catch_configured_unconfigured_and_offline(
    tmp_path: Path,
) -> None:
    clear_weather_cache()
    db_path = tmp_path / "wiring_new.db"
    init_db(db_path)

    # 1. Unconfigured lake -> zero HTTP calls, all-None kwargs, gentle notice
    calls = 0

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T06:00", "2026-06-15T12:00"],
                    "pressure_msl": [1012.0, 1015.0],
                    "wind_speed_10m": [6.0, 9.5],
                    "wind_direction_10m": [225.0, 225.0],
                    "temperature_2m": [14.0, 19.0],
                }
            }
        )

    kwargs_none, notice_none = resolve_environment_for_new_catch(
        "Unconfigured Lake",
        "2026-06-15T12:00",
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=fake_opener,
    )
    assert calls == 0
    assert notice_none is not None and "No coordinates saved" in notice_none
    assert all(v is None for v in kwargs_none.values())

    # 2. Configured lake + online -> weather & moonrise populated, no notice
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    kwargs_ok, notice_ok = resolve_environment_for_new_catch(
        "Pit 2",
        "2026-06-15T12:00",
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=fake_opener,
    )
    assert calls == 1
    assert notice_ok is None
    assert kwargs_ok["air_pressure_hpa"] == 1015.0
    assert kwargs_ok["pressure_trend"] == "Rising"
    assert kwargs_ok["moonrise_at"] is not None

    # 3. Configured lake + offline -> weather None, moonrise still populated, offline notice
    clear_weather_cache()

    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("offline")

    kwargs_off, notice_off = resolve_environment_for_new_catch(
        "Pit 2",
        "2026-06-15T12:00",
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=offline_opener,
    )
    assert notice_off is not None and "offline" in notice_off.lower()
    assert kwargs_off["air_pressure_hpa"] is None
    assert kwargs_off["moonrise_at"] is not None


def test_resolve_environment_for_catch_edit_preserves_or_recalculates(tmp_path: Path) -> None:
    clear_weather_cache()
    db_path = tmp_path / "wiring_edit.db"
    init_db(db_path)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T06:00", db_path=db_path)
    cid = log_catch(
        sid, "Pit 2", "The Point", "Mirror", "Left", 12000,
        caught_at="2026-06-15T10:00", db_path=db_path,
        air_pressure_hpa=1010.0, pressure_trend="Steady",
        wind_direction="W", wind_speed_mph=5.0, temperature_c=15.0,
        moonrise_at="2026-06-15T04:00:00Z", moonset_at="2026-06-15T20:00:00Z",
    )

    # 1. Timestamp unchanged -> returns {} and update_catch preserves existing weather
    unchanged_kwargs, unchanged_notice = resolve_environment_for_catch_edit(
        "Pit 2", "2026-06-15T10:00", "2026-06-15T10:00", db_path=db_path
    )
    assert unchanged_kwargs == {}
    assert unchanged_notice is None
    update_catch(
        cid, "Mirror", "Left", 12500, "The Point", "2026-06-15T10:00",
        db_path=db_path, **unchanged_kwargs,
    )
    row = get_catch_by_id(cid, db_path=db_path)
    assert row is not None and row["air_pressure_hpa"] == 1010.0

    # 2. Timestamp changed offline -> clears stale weather to None, updates astral moonrise
    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("offline")

    off_kwargs, off_notice = resolve_environment_for_catch_edit(
        "Pit 2",
        "2026-06-15T10:00",
        "2026-06-16T14:00",
        db_path=db_path,
        now=datetime(2026, 6, 16, 15, 0, tzinfo=UTC),
        opener=offline_opener,
    )
    assert off_notice is not None and "cleared stale weather" in off_notice.lower()
    update_catch(
        cid, "Mirror", "Left", 12500, "The Point", "2026-06-16T14:00",
        db_path=db_path, **off_kwargs,
    )
    row_after = get_catch_by_id(cid, db_path=db_path)
    assert row_after is not None
    assert row_after["air_pressure_hpa"] is None
    assert row_after["pressure_trend"] is None
    assert row_after["moonrise_at"] != "2026-06-15T04:00:00Z"