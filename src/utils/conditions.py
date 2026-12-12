"""Pure headless bankside conditions and UK carp spawning likelihood engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from src.utils.moon import calculate_moon_details, calculate_moonrise_moonset
from src.utils.weather import extract_weather_snapshot

SLIDER_MIN_DAYS = -7
SLIDER_MAX_DAYS = 7
ROLLING_TEMP_WINDOW_HOURS = 120  # 5-day rolling air-temperature proxy for water warmth
MIN_ROLLING_TEMP_SAMPLES = 24
WARM_WIND_DIRECTIONS = frozenset({"S", "SW", "W", "SE"})

SPAWNING_DISCLAIMER = (
    "Estimate based on season, 5-day air temperature trends, barometric pressure, "
    "wind, and moon phase (no lake water-temperature sensor)."
)


@dataclass(frozen=True)
class SpawningEstimate:
    """Transparent UK carp spawning likelihood estimate for a given timestamp."""

    likelihood: str  # "Low" | "Moderate" | "High" | "Peak" | "Unavailable (Offline)"
    score: int | None  # 0-100 when weather is available, None when offline
    rolling_5d_temp_c: float | None
    factors: tuple[str, ...]
    disclaimer: str = SPAWNING_DISCLAIMER


@dataclass(frozen=True)
class ConditionsReport:
    """Complete bankside conditions snapshot (weather + offline lunar + spawning estimate)."""

    target_dt_utc: datetime
    weather_available: bool
    air_pressure_hpa: float | None
    pressure_trend: str | None
    wind_direction: str | None
    wind_speed_mph: float | None
    temperature_c: float | None
    moon_illumination_pct: float
    moon_phase: str
    moonrise_at: str | None
    moonset_at: str | None
    spawning: SpawningEstimate


def _to_utc_datetime(timestamp: datetime | str) -> datetime:
    dt = datetime.fromisoformat(timestamp.strip()) if isinstance(timestamp, str) else timestamp
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def resolve_slider_datetime(
    day_offset: int,
    *,
    now: datetime | None = None,
) -> datetime:
    """Resolve a -7..+7 day slider offset into a timezone-aware UTC datetime."""
    offset = int(day_offset)
    if not (SLIDER_MIN_DAYS <= offset <= SLIDER_MAX_DAYS):
        raise ValueError(
            f"day_offset must be between {SLIDER_MIN_DAYS} and {SLIDER_MAX_DAYS}, got {offset}."
        )
    base_utc = _to_utc_datetime(now) if now is not None else datetime.now(UTC)
    return base_utc + timedelta(days=offset)


def compute_rolling_mean_temperature(
    hourly_series: dict[str, dict[str, float | None]] | None,
    target_dt: datetime | str,
    *,
    window_hours: int = ROLLING_TEMP_WINDOW_HOURS,
    min_samples: int = MIN_ROLLING_TEMP_SAMPLES,
) -> float | None:
    """Compute the rolling mean air temperature (°C) over the hours leading up to target_dt."""
    if not hourly_series:
        return None

    target_utc = _to_utc_datetime(target_dt)
    anchor_utc = (target_utc + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)

    temps: list[float] = []
    for hours_back in range(window_hours):
        key = (anchor_utc - timedelta(hours=hours_back)).strftime("%Y-%m-%dT%H:00")
        entry = hourly_series.get(key)
        if entry is None:
            continue
        temp_val = entry.get("temperature_c")
        if temp_val is not None:
            temps.append(float(temp_val))

    if len(temps) < min_samples:
        return None
    return round(sum(temps) / len(temps), 1)


def _season_score_and_note(target_utc: datetime) -> tuple[int, bool, str]:
    """Return (points, is_off_season, factor_note) for the UK carp spawning calendar."""
    month = target_utc.month
    day = target_utc.day

    if month in (5, 6):
        return 35, False, "Peak UK carp spawning window (May–June)."
    if (month == 4 and day >= 15) or month == 7:
        return 20, False, "Shoulder UK spawning window (late April / July)."
    if (month == 4 and day < 15) or month == 8:
        return 5, False, "Fringe season (early April / August — spawning uncommon)."
    return 0, True, "Off-season for UK carp spawning (Sept–March)."


def _likelihood_from_score(score: int) -> str:
    if score >= 80:
        return "Peak"
    if score >= 60:
        return "High"
    if score >= 35:
        return "Moderate"
    return "Low"


def evaluate_spawning_estimate(
    target_dt: datetime | str,
    *,
    rolling_5d_temp_c: float | None,
    air_pressure_hpa: float | None,
    pressure_trend: str | None,
    wind_direction: str | None,
    wind_speed_mph: float | None,
    moon_phase: str,
) -> SpawningEstimate:
    """Compute a transparent UK carp spawning likelihood estimate from environmental signals."""
    target_utc = _to_utc_datetime(target_dt)
    season_pts, is_off_season, season_note = _season_score_and_note(target_utc)

    if rolling_5d_temp_c is None:
        return SpawningEstimate(
            likelihood="Unavailable (Offline)",
            score=None,
            rolling_5d_temp_c=None,
            factors=(
                season_note,
                "Weather data unavailable — showing local lunar data only.",
            ),
        )

    factors: list[str] = [season_note]
    score = season_pts

    # 1. Sustained warmth (5-day air-temperature water proxy, max 40 pts)
    if rolling_5d_temp_c >= 18.0:
        score += 40
        factors.append(
            f"Sustained warmth ({rolling_5d_temp_c:.1f}°C 5-day mean) — prime water-temp proxy."
        )
    elif rolling_5d_temp_c >= 15.5:
        score += 30
        factors.append(
            f"Warming trend ({rolling_5d_temp_c:.1f}°C 5-day mean) — approaching spawning range."
        )
    elif rolling_5d_temp_c >= 13.0:
        score += 15
        factors.append(
            f"Mild spell ({rolling_5d_temp_c:.1f}°C 5-day mean) — water likely still warming."
        )
    else:
        factors.append(
            f"Cool spell ({rolling_5d_temp_c:.1f}°C 5-day mean) — below typical spawning warmth."
        )

    # 2. Barometric pressure & wind trigger (max 15 pts)
    if air_pressure_hpa is not None and air_pressure_hpa >= 1015.0 and pressure_trend in ("Rising", "Steady"):
        score += 10
        factors.append(
            f"Settled high pressure ({air_pressure_hpa:.1f} hPa, {pressure_trend})."
        )
    elif pressure_trend == "Rising":
        score += 6
        factors.append("Rising barometric pressure.")
    elif air_pressure_hpa is not None:
        score += 2
        trend_label = pressure_trend or "Steady"
        factors.append(f"Unsettled / lower pressure ({air_pressure_hpa:.1f} hPa, {trend_label}).")

    if wind_speed_mph is not None:
        if wind_speed_mph <= 14.0 and wind_direction in WARM_WIND_DIRECTIONS:
            score += 5
            factors.append(f"Light-to-moderate warm-sector wind ({wind_direction} {wind_speed_mph:.1f} mph).")
        elif wind_speed_mph <= 10.0:
            score += 3
            factors.append(f"Light breeze ({wind_speed_mph:.1f} mph) — calm margins.")
        else:
            factors.append(f"Breezy conditions ({wind_speed_mph:.1f} mph) — cooler surface chop.")

    # 3. Lunar cue (max 10 pts)
    if moon_phase in ("Full Moon", "New Moon"):
        score += 10
        factors.append(f"{moon_phase} — classic spring lunar cue.")
    elif moon_phase in ("Waxing Gibbous", "Waning Gibbous", "Waxing Crescent", "Waning Crescent"):
        score += 5
        factors.append(f"{moon_phase} — moderate lunar cue.")
    else:
        score += 2
        factors.append(f"{moon_phase} — neutral lunar cue.")

    # Domain guardrails: UK carp do not spawn in Sept–March or during a cold snap (<12°C).
    if is_off_season:
        score = min(score, 20)
    elif rolling_5d_temp_c < 12.0:
        score = min(score, 25)

    score = max(0, min(100, score))
    return SpawningEstimate(
        likelihood=_likelihood_from_score(score),
        score=score,
        rolling_5d_temp_c=rolling_5d_temp_c,
        factors=tuple(factors),
    )


def build_conditions_report(
    target_dt: datetime | str,
    latitude: float,
    longitude: float,
    hourly_series: dict[str, dict[str, float | None]] | None = None,
) -> ConditionsReport:
    """Assemble live bankside weather, offline lunar data, and spawning estimate for a timestamp."""
    target_utc = _to_utc_datetime(target_dt)
    moon_info = calculate_moon_details(target_utc)
    lunar_rise_set = calculate_moonrise_moonset(target_utc, latitude, longitude)

    snapshot: dict[str, Any] | None = (
        extract_weather_snapshot(hourly_series, target_utc) if hourly_series else None
    )
    rolling_5d = compute_rolling_mean_temperature(hourly_series, target_utc)
    weather_available = snapshot is not None

    air_pressure = snapshot["air_pressure_hpa"] if snapshot else None
    pressure_trend = snapshot["pressure_trend"] if snapshot else None
    wind_dir = snapshot["wind_direction"] if snapshot else None
    wind_speed = snapshot["wind_speed_mph"] if snapshot else None
    temp_c = snapshot["temperature_c"] if snapshot else None

    spawning = evaluate_spawning_estimate(
        target_utc,
        rolling_5d_temp_c=rolling_5d if weather_available else None,
        air_pressure_hpa=air_pressure,
        pressure_trend=pressure_trend,
        wind_direction=wind_dir,
        wind_speed_mph=wind_speed,
        moon_phase=str(moon_info["phase_name"]),
    )

    return ConditionsReport(
        target_dt_utc=target_utc,
        weather_available=weather_available,
        air_pressure_hpa=air_pressure,
        pressure_trend=pressure_trend,
        wind_direction=wind_dir,
        wind_speed_mph=wind_speed,
        temperature_c=temp_c,
        moon_illumination_pct=float(moon_info["illumination_pct"]),
        moon_phase=str(moon_info["phase_name"]),
        moonrise_at=lunar_rise_set["moonrise_at"],
        moonset_at=lunar_rise_set["moonset_at"],
        spawning=spawning,
    )