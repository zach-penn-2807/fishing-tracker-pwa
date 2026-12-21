"""Pure headless lake-location, weather-backfill, and bankside conditions service.

Zero Streamlit or src.ui imports — shared by the Streamlit compatibility UI and future FastAPI routers.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.database.db import (
    get_all_lake_locations,
    get_known_lakes,
    get_lake_location,
    upsert_lake_location,
)
from src.utils.conditions import (
    ConditionsReport,
    build_conditions_report,
    resolve_slider_datetime,
)
from src.utils.weather import (
    BackfillReport,
    UrlOpener,
    fetch_conditions_window,
    lookup_uk_postcode,
    round_privacy_coords,
)


def can_run_weather_backfill(is_demo_mode: bool) -> bool:
    """Disable bulk Open-Meteo backfills in Public Demo Mode (demo data is pre-seeded)."""
    return not is_demo_mode


def save_lake_location_from_postcode(
    lake_name: str,
    postcode: str,
    *,
    db_path: Path | str | None = None,
    opener: UrlOpener | None = None,
) -> dict[str, Any]:
    """Resolve a UK outward/full postcode to privacy-rounded coords and save to lake_locations."""
    clean_lake = lake_name.strip()
    if not clean_lake:
        raise ValueError("Please enter a lake name.")
    resolved = lookup_uk_postcode(postcode, opener=opener)
    return upsert_lake_location(
        clean_lake,
        resolved["latitude"],
        resolved["longitude"],
        db_path=db_path,
    )


def save_lake_location_manual(
    lake_name: str,
    latitude: float,
    longitude: float,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Round manual coordinates to ~1.1 km swim-privacy precision and save to lake_locations."""
    clean_lake = lake_name.strip()
    if not clean_lake:
        raise ValueError("Please enter a lake name.")
    lat, lon = round_privacy_coords(latitude, longitude)
    return upsert_lake_location(clean_lake, lat, lon, db_path=db_path)


def format_backfill_summary(report: BackfillReport) -> str:
    """Format a BackfillReport into a concise plain-English summary for the Dev Tools UI."""
    if report.total_candidates == 0:
        return "All catches already have weather and lunar data."

    parts = [
        f"Updated weather for {report.weather_updated} catch(es) "
        f"and moonrise/moonset for {report.moon_updated} catch(es) "
        f"({report.api_calls} API call(s))."
    ]
    if report.failed_weather:
        parts.append(
            f"{report.failed_weather} weather lookup(s) failed or timed out (retry when online)."
        )
    if report.skipped_no_location:
        lakes_str = ", ".join(report.unconfigured_lakes)
        parts.append(
            f"Skipped {report.skipped_no_location} catch(es) with no saved lake coordinates ({lakes_str})."
        )
    return " ".join(parts)


def build_conditions_lake_options(db_path: Path | str | None = None) -> list[str]:
    """Return sorted, case-insensitively deduplicated lakes from sessions and lake_locations."""
    merged: dict[str, str] = {}
    for loc in get_all_lake_locations(db_path=db_path):
        name = str(loc["lake"]).strip()
        if name and name.casefold() not in merged:
            merged[name.casefold()] = name
    for lake in get_known_lakes(db_path=db_path):
        name = str(lake).strip()
        if name and name.casefold() not in merged:
            merged[name.casefold()] = name
    return sorted(merged.values(), key=str.casefold)


def format_slider_day_label(day_offset: int, *, now: datetime | None = None) -> str:
    """Format a -7..+7 day slider offset into a clear bankside label."""
    base_utc = (
        now.astimezone(UTC)
        if now is not None and now.tzinfo is not None
        else (now.replace(tzinfo=UTC) if now is not None else datetime.now(UTC))
    )
    target = base_utc + timedelta(days=int(day_offset))
    date_part = target.strftime("%a %d %b")
    if day_offset == 0:
        return f"Today (Now — {date_part})"
    sign = "+" if day_offset > 0 else ""
    unit = "day" if abs(day_offset) == 1 else "days"
    return f"{sign}{day_offset} {unit} ({date_part})"


def format_lunar_time_utc(iso_timestamp: str | None) -> str:
    """Format an ISO-8601 UTC moonrise/moonset string as 'HH:MM UTC', or 'None today'."""
    if not iso_timestamp:
        return "None today"
    dt = datetime.fromisoformat(iso_timestamp)
    dt_utc = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return dt_utc.strftime("%H:%M UTC")


def load_lake_conditions_report(
    lake_name: str,
    day_offset: int = 0,
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
    use_cache: bool = True,
) -> tuple[dict[str, Any] | None, ConditionsReport | None]:
    """Load saved coordinates and build a ConditionsReport (or (None, None) if unconfigured).

    Uses a single 15-minute cached 22-day Open-Meteo window so scrubbing the -7..+7 slider
    makes zero extra API calls. Gracefully degrades to offline lunar-only data if unreachable.
    """
    loc = get_lake_location(lake_name, db_path=db_path)
    if loc is None:
        return None, None

    lat = float(loc["latitude"])
    lon = float(loc["longitude"])
    target_dt = resolve_slider_datetime(day_offset, now=now)
    hourly_series = fetch_conditions_window(
        lat,
        lon,
        opener=opener,
        use_cache=use_cache,
    )
    report = build_conditions_report(target_dt, lat, lon, hourly_series=hourly_series)
    return loc, report
