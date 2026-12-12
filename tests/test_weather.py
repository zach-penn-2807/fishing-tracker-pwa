from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from src.utils.weather import (
    ARCHIVE_API_URL,
    FORECAST_API_URL,
    clear_weather_cache,
    compute_pressure_trend,
    degrees_to_cardinal_8,
    enrich_catch_environment,
    fetch_conditions_window,
    fetch_weather_for_catch,
    lookup_uk_postcode,
    round_privacy_coords,
    select_open_meteo_endpoint,
)


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


@pytest.fixture(autouse=True)
def _reset_caches() -> None:
    clear_weather_cache()


def test_round_privacy_coords_and_bounds() -> None:
    assert round_privacy_coords(52.04189, -0.75941) == (52.04, -0.76)
    with pytest.raises(ValueError, match="Latitude"):
        round_privacy_coords(95.0, 0.0)
    with pytest.raises(ValueError, match="Longitude"):
        round_privacy_coords(52.0, -181.0)


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [
        (0, "N"),
        (22.4, "N"),
        (22.6, "NE"),
        (90, "E"),
        (135, "SE"),
        (180, "S"),
        (225, "SW"),
        (270, "W"),
        (315, "NW"),
        (359.9, "N"),
        (None, None),
    ],
)
def test_degrees_to_cardinal_8(degrees: float | None, expected: str | None) -> None:
    assert degrees_to_cardinal_8(degrees) == expected


def test_compute_pressure_trend_thresholds() -> None:
    assert compute_pressure_trend(1015.0, 1013.5) == "Rising"
    assert compute_pressure_trend(1012.0, 1013.0) == "Falling"
    assert compute_pressure_trend(1013.5, 1013.0) == "Steady"
    assert compute_pressure_trend(1013.0, None) is None
    assert compute_pressure_trend(None, 1013.0) is None


def test_select_open_meteo_endpoint_routing() -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    assert select_open_meteo_endpoint("2026-06-15T10:00:00Z", now=now) == FORECAST_API_URL
    assert select_open_meteo_endpoint("2026-06-10T12:00:00Z", now=now) == FORECAST_API_URL
    assert select_open_meteo_endpoint("2026-06-09T12:00:00Z", now=now) == ARCHIVE_API_URL
    assert select_open_meteo_endpoint("2024-05-11T04:15:00Z", now=now) == ARCHIVE_API_URL


def test_lookup_uk_postcode_outcode_and_full() -> None:
    captured_urls: list[str] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        assert timeout == 3.0
        captured_urls.append(req.full_url)
        return _FakeResponse(
            {
                "status": 200,
                "result": {
                    "outcode": "MK7",
                    "latitude": 52.02491,
                    "longitude": -0.71042,
                },
            }
        )

    outcode_res = lookup_uk_postcode(" mk7 ", opener=fake_opener)
    assert outcode_res == {"latitude": 52.02, "longitude": -0.71, "label": "MK7"}
    assert captured_urls[-1].endswith("/outcodes/MK7")

    full_res = lookup_uk_postcode("MK7 6AA", opener=fake_opener)
    assert full_res["latitude"] == 52.02
    assert captured_urls[-1].endswith("/postcodes/MK76AA")


def test_lookup_uk_postcode_rejects_invalid_and_handles_offline() -> None:
    with pytest.raises(ValueError, match="valid UK postcode"):
        lookup_uk_postcode("NOT_A_POSTCODE")

    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("timed out")

    with pytest.raises(RuntimeError, match="offline or timed out"):
        lookup_uk_postcode("MK7", opener=offline_opener)


def test_fetch_weather_for_catch_midnight_crossing_and_archive_routing() -> None:
    captured: list[tuple[str, float]] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        captured.append((req.full_url, timeout))
        return _FakeResponse(
            {
                "hourly": {
                    "time": ["2025-05-10T20:00", "2025-05-11T02:00"],
                    "pressure_msl": [1016.4, 1014.1],
                    "wind_speed_10m": [8.2, 11.46],
                    "wind_direction_10m": [210.0, 225.0],
                    "temperature_2m": [14.0, 11.24],
                }
            }
        )

    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    result = fetch_weather_for_catch(
        "2025-05-11T02:15:00Z",
        52.041,
        -0.759,
        now=now,
        opener=fake_opener,
    )

    assert len(captured) == 1
    url, timeout = captured[0]
    assert url.startswith(ARCHIVE_API_URL)
    assert "start_date=2025-05-10" in url
    assert "end_date=2025-05-11" in url
    assert timeout == 3.0

    assert result == {
        "air_pressure_hpa": 1014.1,
        "pressure_trend": "Falling",
        "wind_direction": "SW",
        "wind_speed_mph": 11.5,
        "temperature_c": 11.2,
    }


def test_fetch_weather_for_catch_offline_returns_none_non_blocking() -> None:
    def failing_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("3s timeout exceeded")

    res = fetch_weather_for_catch(
        "2026-06-15T10:00:00Z",
        52.04,
        -0.76,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=failing_opener,
    )
    assert res is None


def test_fetch_conditions_window_caches_for_15_minutes() -> None:
    calls = 0

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        nonlocal calls
        calls += 1
        assert "past_days=14" in req.full_url
        assert "forecast_days=8" in req.full_url
        return _FakeResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T12:00"],
                    "pressure_msl": [1018.0],
                    "wind_speed_10m": [6.0],
                    "wind_direction_10m": [180.0],
                    "temperature_2m": [20.5],
                }
            }
        )

    first = fetch_conditions_window(52.04, -0.76, opener=fake_opener, now_monotonic=1000.0)
    second = fetch_conditions_window(52.04, -0.76, opener=fake_opener, now_monotonic=1500.0)
    third = fetch_conditions_window(52.04, -0.76, opener=fake_opener, now_monotonic=2000.0)

    assert first is not None and second == first and third == first
    assert calls == 2  # Hit cache at 1500s, expired at 2000s (TTL = 900s)


def test_enrich_catch_environment_online_offline_and_no_coords() -> None:
    calls = 0

    def online_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        nonlocal calls
        calls += 1
        return _FakeResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T06:00", "2026-06-15T12:00"],
                    "pressure_msl": [1010.0, 1012.5],
                    "wind_speed_10m": [5.0, 9.0],
                    "wind_direction_10m": [90.0, 135.0],
                    "temperature_2m": [15.0, 21.0],
                }
            }
        )

    # 1. Missing coordinates -> zero HTTP calls, all None
    no_coords = enrich_catch_environment("2026-06-15T12:00:00Z", None, None, opener=online_opener)
    assert calls == 0
    assert no_coords.weather_fetched is False
    assert no_coords.moon_fetched is False
    assert all(v is None for v in no_coords.to_db_kwargs().values())

    # 2. Online -> weather + moonrise/moonset populated
    online = enrich_catch_environment(
        "2026-06-15T12:00:00Z",
        52.04,
        -0.76,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=online_opener,
    )
    assert online.weather_fetched is True
    assert online.moon_fetched is True
    assert online.pressure_trend == "Rising"
    assert online.wind_direction == "SE"
    assert online.moonrise_at is not None

    # 3. Offline -> weather None, but astral moonrise/moonset still populated locally
    def offline_opener(req: Any, timeout: float = 0.0) -> Any:
        raise OSError("No network")

    clear_weather_cache()
    offline = enrich_catch_environment(
        "2026-06-15T12:00:00Z",
        52.04,
        -0.76,
        now=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        opener=offline_opener,
    )
    assert offline.weather_fetched is False
    assert offline.moon_fetched is True
    assert offline.air_pressure_hpa is None
    assert offline.moonrise_at is not None