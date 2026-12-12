from __future__ import annotations

import math
from datetime import UTC, datetime

from astral import Observer
from astral.moon import moonrise, moonset

SYNODIC_MONTH_DAYS = 29.53058867
NEW_MOON_EPOCH_UTC = datetime(2000, 1, 6, 18, 14, 0, tzinfo=UTC)

MOON_PHASES = [
    "New Moon",
    "Waxing Crescent",
    "First Quarter",
    "Waxing Gibbous",
    "Full Moon",
    "Waning Gibbous",
    "Third Quarter",
    "Waning Crescent",
]


def _to_utc_datetime(timestamp: datetime | str) -> datetime:
    """Convert a datetime or ISO-8601 string into a timezone-aware UTC datetime."""
    dt = datetime.fromisoformat(timestamp.strip()) if isinstance(timestamp, str) else timestamp
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _format_utc_iso(dt: datetime) -> str:
    """Format a timezone-aware datetime as canonical ISO-8601 UTC ending in 'Z'."""
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def calculate_moon_details(caught_at: datetime) -> dict:
    """Return moon illumination percentage, phase name, and cycle age for a timestamp."""
    dt_utc = _to_utc_datetime(caught_at)
    elapsed_days = (dt_utc - NEW_MOON_EPOCH_UTC).total_seconds() / 86400.0
    age_days = elapsed_days % SYNODIC_MONTH_DAYS
    fraction = age_days / SYNODIC_MONTH_DAYS

    illumination_pct = round(((1.0 - math.cos(2.0 * math.pi * fraction)) / 2.0) * 100.0, 1)
    bucket_index = int(((fraction + (1.0 / 16.0)) % 1.0) * 8.0)
    phase_name = MOON_PHASES[bucket_index]

    return {
        "illumination_pct": illumination_pct,
        "phase_name": phase_name,
        "age_days": round(age_days, 2),
    }


def calculate_moonrise_moonset(
    timestamp: datetime | str,
    latitude: float,
    longitude: float,
) -> dict[str, str | None]:
    """Return ISO-8601 UTC moonrise_at and moonset_at for a date and location.

    Returns ``None`` for either event when no moonrise or moonset occurs on that UTC date.
    """
    lat = float(latitude)
    lon = float(longitude)
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Latitude must be between -90 and 90, got {lat}.")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Longitude must be between -180 and 180, got {lon}.")

    dt_utc = _to_utc_datetime(timestamp)
    observer = Observer(latitude=lat, longitude=lon)
    target_date = dt_utc.date()

    try:
        rise_dt = moonrise(observer, date=target_date, tzinfo=UTC)
        moonrise_iso: str | None = _format_utc_iso(rise_dt)
    except ValueError:
        moonrise_iso = None

    try:
        set_dt = moonset(observer, date=target_date, tzinfo=UTC)
        moonset_iso: str | None = _format_utc_iso(set_dt)
    except ValueError:
        moonset_iso = None

    return {
        "moonrise_at": moonrise_iso,
        "moonset_at": moonset_iso,
    }


def format_moon_label(illumination_pct: float, phase_name: str) -> str:
    """Format moon data consistently for badges and analytics labels."""
    return f"{illumination_pct:.1f}% ({phase_name})"