from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.utils.conditions import (
    SPAWNING_DISCLAIMER,
    build_conditions_report,
    compute_rolling_mean_temperature,
    evaluate_spawning_estimate,
    resolve_slider_datetime,
)


def _make_hourly_series(
    anchor_utc: datetime,
    *,
    hours_back: int = 130,
    temp_c: float = 19.5,
    pressure_hpa: float = 1020.0,
    prior_pressure_hpa: float = 1018.0,
    wind_speed_mph: float = 7.0,
    wind_dir_deg: float = 225.0,
) -> dict[str, dict[str, float | None]]:
    """Build a synthetic hourly series covering [anchor - hours_back, anchor]."""
    series: dict[str, dict[str, float | None]] = {}
    base = anchor_utc.replace(minute=0, second=0, microsecond=0)
    for offset in range(hours_back + 1):
        dt = base - timedelta(hours=offset)
        key = dt.strftime("%Y-%m-%dT%H:00")
        p_val = prior_pressure_hpa if offset >= 6 else pressure_hpa
        series[key] = {
            "air_pressure_hpa": p_val,
            "wind_speed_mph": wind_speed_mph,
            "wind_direction_deg": wind_dir_deg,
            "temperature_c": temp_c,
        }
    return series


def test_resolve_slider_datetime_bounds() -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    assert resolve_slider_datetime(0, now=now) == now
    assert resolve_slider_datetime(-7, now=now) == now - timedelta(days=7)
    assert resolve_slider_datetime(7, now=now) == now + timedelta(days=7)

    with pytest.raises(ValueError, match="day_offset"):
        resolve_slider_datetime(-8, now=now)
    with pytest.raises(ValueError, match="day_offset"):
        resolve_slider_datetime(8, now=now)


def test_compute_rolling_mean_temperature_and_min_samples() -> None:
    target = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    full_series = _make_hourly_series(target, hours_back=120, temp_c=18.4)
    assert compute_rolling_mean_temperature(full_series, target) == 18.4

    sparse_series = _make_hourly_series(target, hours_back=10, temp_c=18.4)
    assert compute_rolling_mean_temperature(sparse_series, target) is None
    assert compute_rolling_mean_temperature(None, target) is None


def test_build_conditions_report_peak_june_spawning() -> None:
    # 2026-05-31 is a Full Moon in peak UK spawning season
    target = datetime(2026, 5, 31, 12, 0, tzinfo=UTC)
    series = _make_hourly_series(
        target,
        temp_c=19.5,
        pressure_hpa=1021.0,
        prior_pressure_hpa=1018.5,
        wind_speed_mph=7.0,
        wind_dir_deg=225.0,  # SW
    )

    report = build_conditions_report(target, 52.04, -0.76, hourly_series=series)
    assert report.weather_available is True
    assert report.air_pressure_hpa == 1021.0
    assert report.pressure_trend == "Rising"
    assert report.wind_direction == "SW"
    assert report.wind_speed_mph == 7.0
    assert report.temperature_c == 19.5
    assert report.spawning.likelihood == "Peak"
    assert report.spawning.score is not None and report.spawning.score >= 80
    assert report.spawning.rolling_5d_temp_c == 19.5
    assert report.spawning.disclaimer == SPAWNING_DISCLAIMER


def test_spawning_off_season_guardrail_caps_at_low() -> None:
    estimate = evaluate_spawning_estimate(
        datetime(2026, 12, 12, 12, 0, tzinfo=UTC),
        rolling_5d_temp_c=19.0,  # Even a freak warm spell in December
        air_pressure_hpa=1025.0,
        pressure_trend="Rising",
        wind_direction="SW",
        wind_speed_mph=5.0,
        moon_phase="Full Moon",
    )
    assert estimate.likelihood == "Low"
    assert estimate.score is not None and estimate.score <= 20
    assert any("Off-season" in factor for factor in estimate.factors)


def test_spawning_cold_snap_in_may_caps_at_low() -> None:
    estimate = evaluate_spawning_estimate(
        datetime(2026, 5, 20, 12, 0, tzinfo=UTC),
        rolling_5d_temp_c=9.5,
        air_pressure_hpa=1022.0,
        pressure_trend="Rising",
        wind_direction="SW",
        wind_speed_mph=6.0,
        moon_phase="Full Moon",
    )
    assert estimate.likelihood == "Low"
    assert estimate.score is not None and estimate.score <= 25


def test_build_conditions_report_offline_lunar_only_fallback() -> None:
    target = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    report = build_conditions_report(target, 52.04, -0.76, hourly_series=None)

    assert report.weather_available is False
    assert report.air_pressure_hpa is None
    assert report.pressure_trend is None
    assert report.wind_direction is None
    assert report.wind_speed_mph is None
    assert report.temperature_c is None
    assert report.spawning.likelihood == "Unavailable (Offline)"
    assert report.spawning.score is None
    assert 0.0 <= report.moon_illumination_pct <= 100.0
    assert isinstance(report.moon_phase, str)
    assert report.moonrise_at is not None or report.moonset_at is not None