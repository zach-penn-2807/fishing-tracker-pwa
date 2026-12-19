"""Pure Open-Meteo weather, UK postcode lookup, and catch environment enrichment helpers."""

from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.database.db import (
    get_all_lake_locations,
    get_catches_missing_environment,
    update_catch,
)
from src.utils.moon import calculate_moonrise_moonset

DEFAULT_TIMEOUT_SECONDS = 3.0
FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"
POSTCODES_API_BASE = "https://api.postcodes.io"

FORECAST_CUTOFF_DAYS = 5
PRESSURE_TREND_THRESHOLD_HPA = 1.0
CONDITIONS_CACHE_TTL_SECONDS = 900.0
MAX_WEATHER_CACHE_ENTRIES = 256
MAX_CONDITIONS_WINDOW_CACHE_ENTRIES = 64
COORD_PRECISION_DECIMALS = 2
DEFAULT_BACKFILL_BATCH_DAYS = 30

CARDINAL_DIRECTIONS: tuple[str, ...] = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
_WEATHER_FIELDS: tuple[str, ...] = (
    "air_pressure_hpa",
    "pressure_trend",
    "wind_direction",
    "wind_speed_mph",
    "temperature_c",
)
_HOURLY_VARS = "temperature_2m,pressure_msl,wind_speed_10m,wind_direction_10m"
_UK_OUTCODE_RE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?$")
_UK_FULL_POSTCODE_RE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?\d[A-Z]{2}$")

UrlOpener = Callable[..., Any]

# In-memory TTL caches keyed by rounded coordinates (cleared in tests via clear_weather_cache()).
_CATCH_WEATHER_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_CONDITIONS_WINDOW_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, dict[str, float | None]]]] = {}


@dataclass(frozen=True)
class CatchEnvironment:
    """Automated weather and lunar rise/set fields ready for db.log_catch / db.update_catch."""

    air_pressure_hpa: float | None = None
    pressure_trend: str | None = None
    wind_direction: str | None = None
    wind_speed_mph: float | None = None
    temperature_c: float | None = None
    moonrise_at: str | None = None
    moonset_at: str | None = None
    weather_fetched: bool = False
    moon_fetched: bool = False

    def to_db_kwargs(self) -> dict[str, Any]:
        """Return the exact 7 v2.1 keyword arguments accepted by db.log_catch and db.update_catch."""
        return {
            "air_pressure_hpa": self.air_pressure_hpa,
            "pressure_trend": self.pressure_trend,
            "wind_direction": self.wind_direction,
            "wind_speed_mph": self.wind_speed_mph,
            "temperature_c": self.temperature_c,
            "moonrise_at": self.moonrise_at,
            "moonset_at": self.moonset_at,
        }


@dataclass(frozen=True)
class BackfillReport:
    """Summary of a batched Dev Tools weather and moonrise/moonset backfill run."""

    total_candidates: int = 0
    weather_updated: int = 0
    moon_updated: int = 0
    failed_weather: int = 0
    skipped_no_location: int = 0
    unconfigured_lakes: tuple[str, ...] = ()
    api_calls: int = 0


def clear_weather_cache() -> None:
    """Clear in-memory Open-Meteo TTL caches (primarily for tests and manual refresh)."""
    _CATCH_WEATHER_CACHE.clear()
    _CONDITIONS_WINDOW_CACHE.clear()


def _store_cache_entry(
    cache: dict[tuple[Any, ...], tuple[float, Any]],
    cache_key: tuple[Any, ...],
    mono_now: float,
    value: Any,
    *,
    max_entries: int,
    ttl_seconds: float = CONDITIONS_CACHE_TTL_SECONDS,
) -> None:
    """Store a cache entry while pruning expired keys and enforcing a strict max_entries cap."""
    if max_entries <= 0:
        cache.clear()
        return

    if cache_key not in cache and len(cache) >= max_entries:
        expired_keys = [
            key
            for key, (cached_at, _) in cache.items()
            if (mono_now - cached_at) >= ttl_seconds
        ]
        for key in expired_keys:
            cache.pop(key, None)

        while len(cache) >= max_entries:
            oldest_key = min(cache, key=lambda key: cache[key][0])
            cache.pop(oldest_key, None)

    cache[cache_key] = (mono_now, value)


def _to_utc_datetime(timestamp: datetime | str) -> datetime:
    dt = datetime.fromisoformat(timestamp.strip()) if isinstance(timestamp, str) else timestamp
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def round_privacy_coords(latitude: float, longitude: float) -> tuple[float, float]:
    """Validate and round coordinates to ~1.1 km precision (2 decimal places) for swim privacy."""
    lat = float(latitude)
    lon = float(longitude)
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Latitude must be between -90 and 90, got {lat}.")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Longitude must be between -180 and 180, got {lon}.")
    return round(lat, COORD_PRECISION_DECIMALS), round(lon, COORD_PRECISION_DECIMALS)


def degrees_to_cardinal_8(degrees: float | int | None) -> str | None:
    """Convert compass bearing in degrees (0-360) to an 8-point cardinal label."""
    if degrees is None or isinstance(degrees, bool):
        return None
    normalized = float(degrees) % 360.0
    index = int((normalized + 22.5) // 45.0) % 8
    return CARDINAL_DIRECTIONS[index]


def compute_pressure_trend(
    current_hpa: float | None,
    prior_hpa: float | None,
    *,
    threshold_hpa: float = PRESSURE_TREND_THRESHOLD_HPA,
) -> str | None:
    """Classify 6-hour barometric pressure change as Rising, Falling, or Steady."""
    if current_hpa is None or prior_hpa is None:
        return None
    delta = float(current_hpa) - float(prior_hpa)
    if delta >= threshold_hpa:
        return "Rising"
    if delta <= -threshold_hpa:
        return "Falling"
    return "Steady"


def select_open_meteo_endpoint(
    target_dt: datetime | str,
    *,
    now: datetime | None = None,
) -> str:
    """Route recent/future timestamps (<= 5 days old) to Forecast API and older ones to Archive API."""
    target_utc = _to_utc_datetime(target_dt)
    now_utc = _to_utc_datetime(now) if now is not None else datetime.now(UTC)
    if (now_utc - target_utc) <= timedelta(days=FORECAST_CUTOFF_DAYS):
        return FORECAST_API_URL
    return ARCHIVE_API_URL


def _http_get_json(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
) -> dict[str, Any]:
    """Perform a GET request with a strict timeout and decode the JSON body."""
    http_open = opener if opener is not None else urlopen
    request = Request(url, headers={"User-Agent": "DadFishingPWA/2.8"})
    with http_open(request, timeout=timeout) as response:
        raw = response.read()
    body = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from remote API.")
    return parsed


def lookup_uk_postcode(
    postcode: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
) -> dict[str, Any]:
    """Resolve a UK outward code (e.g. 'MK7') or full postcode into privacy-rounded lat/lon."""
    compact = re.sub(r"\s+", "", str(postcode or "").strip().upper())
    if not compact:
        raise ValueError("Please enter a UK postcode or outward code (e.g. MK7).")

    if _UK_OUTCODE_RE.match(compact):
        url = f"{POSTCODES_API_BASE}/outcodes/{compact}"
    elif _UK_FULL_POSTCODE_RE.match(compact):
        url = f"{POSTCODES_API_BASE}/postcodes/{compact}"
    else:
        raise ValueError(
            f"'{postcode.strip()}' does not look like a valid UK postcode or outward code."
        )

    try:
        payload = _http_get_json(url, timeout=timeout, opener=opener)
    except Exception as exc:
        raise RuntimeError(
            "Could not reach postcode lookup service (offline or timed out). "
            "You can enter approximate latitude and longitude manually instead."
        ) from exc

    result = payload.get("result")
    if payload.get("status") != 200 or not isinstance(result, dict):
        raise ValueError(f"UK postcode '{postcode.strip()}' was not found.")

    raw_lat = result.get("latitude")
    raw_lon = result.get("longitude")
    if raw_lat is None or raw_lon is None:
        raise ValueError(f"No coordinates available for '{postcode.strip()}'.")

    lat, lon = round_privacy_coords(float(raw_lat), float(raw_lon))
    label = str(result.get("outcode") or result.get("postcode") or compact)
    return {"latitude": lat, "longitude": lon, "label": label}


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_hourly_series(payload: dict[str, Any]) -> dict[str, dict[str, float | None]]:
    """Parse an Open-Meteo 'hourly' payload into an hour-keyed lookup dict ('YYYY-MM-DDTHH:00')."""
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        return {}

    times = hourly.get("time") or []
    pressures = hourly.get("pressure_msl") or []
    wind_speeds = hourly.get("wind_speed_10m") or []
    wind_dirs = hourly.get("wind_direction_10m") or []
    temps = hourly.get("temperature_2m") or []

    series: dict[str, dict[str, float | None]] = {}
    for idx, raw_time in enumerate(times):
        if not isinstance(raw_time, str) or len(raw_time) < 16:
            continue
        hour_key = raw_time[:16]
        series[hour_key] = {
            "air_pressure_hpa": _safe_float(pressures[idx]) if idx < len(pressures) else None,
            "wind_speed_mph": _safe_float(wind_speeds[idx]) if idx < len(wind_speeds) else None,
            "wind_direction_deg": _safe_float(wind_dirs[idx]) if idx < len(wind_dirs) else None,
            "temperature_c": _safe_float(temps[idx]) if idx < len(temps) else None,
        }
    return series


def extract_weather_snapshot(
    hourly_series: dict[str, dict[str, float | None]],
    target_dt: datetime | str,
) -> dict[str, Any] | None:
    """Extract canonical v2.1 weather fields and 6-hour pressure trend for a timestamp."""
    if not hourly_series:
        return None

    target_utc = _to_utc_datetime(target_dt)
    rounded_utc = (target_utc + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    floored_utc = target_utc.replace(minute=0, second=0, microsecond=0)

    rounded_key = rounded_utc.strftime("%Y-%m-%dT%H:00")
    floored_key = floored_utc.strftime("%Y-%m-%dT%H:00")

    if rounded_key in hourly_series:
        active_dt = rounded_utc
        current = hourly_series[rounded_key]
    elif floored_key in hourly_series:
        active_dt = floored_utc
        current = hourly_series[floored_key]
    else:
        return None

    prior_key = (active_dt - timedelta(hours=6)).strftime("%Y-%m-%dT%H:00")
    prior = hourly_series.get(prior_key)

    pressure = current.get("air_pressure_hpa")
    prior_pressure = prior.get("air_pressure_hpa") if prior else None
    wind_speed = current.get("wind_speed_mph")
    wind_dir_deg = current.get("wind_direction_deg")
    temp_c = current.get("temperature_c")

    if all(v is None for v in (pressure, wind_speed, wind_dir_deg, temp_c)):
        return None

    return {
        "air_pressure_hpa": round(pressure, 1) if pressure is not None else None,
        "pressure_trend": compute_pressure_trend(pressure, prior_pressure),
        "wind_direction": degrees_to_cardinal_8(wind_dir_deg),
        "wind_speed_mph": round(wind_speed, 1) if wind_speed is not None else None,
        "temperature_c": round(temp_c, 1) if temp_c is not None else None,
    }


def fetch_hourly_range(
    latitude: float,
    longitude: float,
    start_date: str,
    end_date: str,
    *,
    endpoint: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
) -> dict[str, dict[str, float | None]] | None:
    """Fetch an hourly Open-Meteo range for [start_date, end_date]; returns None on error/timeout."""
    lat, lon = round_privacy_coords(latitude, longitude)
    query = urlencode(
        {
            "latitude": f"{lat:.2f}",
            "longitude": f"{lon:.2f}",
            "hourly": _HOURLY_VARS,
            "wind_speed_unit": "mph",
            "timezone": "UTC",
            "start_date": start_date,
            "end_date": end_date,
        }
    )
    url = f"{endpoint}?{query}"
    try:
        payload = _http_get_json(url, timeout=timeout, opener=opener)
    except Exception:
        return None
    series = parse_hourly_series(payload)
    return series if series else None


def fetch_weather_for_catch(
    caught_at: datetime | str,
    latitude: float,
    longitude: float,
    *,
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
    use_cache: bool = True,
    now_monotonic: float | None = None,
) -> dict[str, Any] | None:
    """Fetch v2.1 weather fields for a catch timestamp with a strict 3s timeout and graceful fallback."""
    lat, lon = round_privacy_coords(latitude, longitude)
    target_utc = _to_utc_datetime(caught_at)
    rounded_utc = (target_utc + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    hour_key = rounded_utc.strftime("%Y-%m-%dT%H:00")
    endpoint = select_open_meteo_endpoint(target_utc, now=now)

    mono_now = time.monotonic() if now_monotonic is None else now_monotonic
    cache_key = (lat, lon, hour_key, endpoint)
    if use_cache:
        cached = _CATCH_WEATHER_CACHE.get(cache_key)
        if cached is not None:
            if (mono_now - cached[0]) < CONDITIONS_CACHE_TTL_SECONDS:
                return dict(cached[1])
            _CATCH_WEATHER_CACHE.pop(cache_key, None)

    start_date = (rounded_utc - timedelta(hours=6)).date().isoformat()
    end_date = rounded_utc.date().isoformat()
    series = fetch_hourly_range(
        lat,
        lon,
        start_date,
        end_date,
        endpoint=endpoint,
        timeout=timeout,
        opener=opener,
    )
    if not series:
        return None

    snapshot = extract_weather_snapshot(series, target_utc)
    if snapshot is not None and use_cache:
        _store_cache_entry(
            _CATCH_WEATHER_CACHE,
            cache_key,
            mono_now,
            dict(snapshot),
            max_entries=MAX_WEATHER_CACHE_ENTRIES,
        )
    return snapshot


def fetch_conditions_window(
    latitude: float,
    longitude: float,
    *,
    past_days: int = 14,
    forecast_days: int = 8,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
    use_cache: bool = True,
    now_monotonic: float | None = None,
) -> dict[str, dict[str, float | None]] | None:
    """Fetch a single cached Open-Meteo window (past + forecast) for the Conditions & Spawning tab."""
    lat, lon = round_privacy_coords(latitude, longitude)
    mono_now = time.monotonic() if now_monotonic is None else now_monotonic
    cache_key = (lat, lon, int(past_days), int(forecast_days))

    if use_cache:
        cached = _CONDITIONS_WINDOW_CACHE.get(cache_key)
        if cached is not None:
            if (mono_now - cached[0]) < CONDITIONS_CACHE_TTL_SECONDS:
                return dict(cached[1])
            _CONDITIONS_WINDOW_CACHE.pop(cache_key, None)

    query = urlencode(
        {
            "latitude": f"{lat:.2f}",
            "longitude": f"{lon:.2f}",
            "hourly": _HOURLY_VARS,
            "wind_speed_unit": "mph",
            "timezone": "UTC",
            "past_days": int(past_days),
            "forecast_days": int(forecast_days),
        }
    )
    url = f"{FORECAST_API_URL}?{query}"
    try:
        payload = _http_get_json(url, timeout=timeout, opener=opener)
    except Exception:
        return None

    series = parse_hourly_series(payload)
    if not series:
        return None

    if use_cache:
        _store_cache_entry(
            _CONDITIONS_WINDOW_CACHE,
            cache_key,
            mono_now,
            dict(series),
            max_entries=MAX_CONDITIONS_WINDOW_CACHE_ENTRIES,
        )
    return series


def enrich_catch_environment(
    caught_at: datetime | str,
    latitude: float | None,
    longitude: float | None,
    *,
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
    use_cache: bool = True,
) -> CatchEnvironment:
    """Compute offline moonrise/moonset and fetch Open-Meteo weather (non-blocking on failure).

    If coordinates are missing (lake not configured), returns all-None fields with zero HTTP calls.
    If Open-Meteo times out or is offline, weather fields remain None while moonrise/moonset still populate.
    """
    if latitude is None or longitude is None:
        return CatchEnvironment()

    lat, lon = round_privacy_coords(latitude, longitude)
    lunar = calculate_moonrise_moonset(caught_at, lat, lon)
    weather = fetch_weather_for_catch(
        caught_at,
        lat,
        lon,
        now=now,
        timeout=timeout,
        opener=opener,
        use_cache=use_cache,
    )

    if weather is None:
        return CatchEnvironment(
            moonrise_at=lunar["moonrise_at"],
            moonset_at=lunar["moonset_at"],
            weather_fetched=False,
            moon_fetched=True,
        )

    return CatchEnvironment(
        air_pressure_hpa=weather["air_pressure_hpa"],
        pressure_trend=weather["pressure_trend"],
        wind_direction=weather["wind_direction"],
        wind_speed_mph=weather["wind_speed_mph"],
        temperature_c=weather["temperature_c"],
        moonrise_at=lunar["moonrise_at"],
        moonset_at=lunar["moonset_at"],
        weather_fetched=True,
        moon_fetched=True,
    )


def _has_missing_weather(catch: dict[str, Any]) -> bool:
    return any(catch.get(field) is None for field in _WEATHER_FIELDS)


def _has_missing_lunar(catch: dict[str, Any]) -> bool:
    return catch.get("moonrise_at") is None and catch.get("moonset_at") is None


def _cluster_by_date_span(
    items: list[tuple[datetime, dict[str, Any]]],
    max_span_days: int,
) -> list[list[tuple[datetime, dict[str, Any]]]]:
    """Split chronologically sorted (dt, catch) pairs into date clusters <= max_span_days wide."""
    if not items:
        return []
    clusters: list[list[tuple[datetime, dict[str, Any]]]] = [[items[0]]]
    cluster_start_date = items[0][0].date()
    for item in items[1:]:
        if (item[0].date() - cluster_start_date).days <= max_span_days:
            clusters[-1].append(item)
        else:
            clusters.append([item])
            cluster_start_date = item[0].date()
    return clusters


def backfill_missing_environment(
    db_path: Path | str | None = None,
    *,
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
    max_batch_span_days: int = DEFAULT_BACKFILL_BATCH_DAYS,
) -> BackfillReport:
    """Batch-enrich catches missing weather or moonrise/moonset using saved lake_locations."""
    candidates = get_catches_missing_environment(db_path=db_path)
    if not candidates:
        return BackfillReport()

    locations_by_key = {
        loc["lake"].strip().casefold(): loc
        for loc in get_all_lake_locations(db_path=db_path)
    }

    skipped_no_location = 0
    unconfigured: dict[str, str] = {}
    moon_only: list[tuple[dict[str, Any], dict[str, Any]]] = []
    weather_groups: dict[tuple[str, str], list[tuple[datetime, dict[str, Any]]]] = defaultdict(list)

    for catch in candidates:
        lake_name = str(catch["lake_name"]).strip()
        lake_key = lake_name.casefold()
        loc = locations_by_key.get(lake_key)
        if loc is None:
            skipped_no_location += 1
            unconfigured.setdefault(lake_key, lake_name)
            continue

        if _has_missing_weather(catch):
            dt_utc = _to_utc_datetime(catch["caught_at"])
            endpoint = select_open_meteo_endpoint(dt_utc, now=now)
            weather_groups[(lake_key, endpoint)].append((dt_utc, catch))
        elif _has_missing_lunar(catch):
            moon_only.append((catch, loc))

    weather_updated = 0
    moon_updated = 0
    failed_weather = 0
    api_calls = 0

    # 1. Lunar-only catches require zero HTTP calls.
    for catch, loc in moon_only:
        lunar = calculate_moonrise_moonset(
            catch["caught_at"],
            float(loc["latitude"]),
            float(loc["longitude"]),
        )
        if lunar["moonrise_at"] is not None or lunar["moonset_at"] is not None:
            update_catch(
                catch_id=int(catch["id"]),
                carp_type=str(catch["carp_type"]),
                rod=str(catch["rod"]),
                weight_grams=int(catch["weight_grams"]),
                swim_name=str(catch["swim_name"]),
                caught_at=str(catch["caught_at"]),
                description=str(catch.get("description") or ""),
                notes=str(catch.get("notes") or ""),
                db_path=db_path,
                moonrise_at=lunar["moonrise_at"],
                moonset_at=lunar["moonset_at"],
            )
            moon_updated += 1

    # 2. Batched weather (+ lunar) catches grouped by (lake, endpoint) and date span.
    for (lake_key, endpoint), items in weather_groups.items():
        loc = locations_by_key[lake_key]
        lat = float(loc["latitude"])
        lon = float(loc["longitude"])
        items.sort(key=lambda pair: (pair[0], int(pair[1]["id"])))

        for cluster in _cluster_by_date_span(items, max_batch_span_days):
            start_date = (cluster[0][0] - timedelta(hours=6)).date().isoformat()
            end_date = (cluster[-1][0] + timedelta(hours=1)).date().isoformat()
            series = fetch_hourly_range(
                lat,
                lon,
                start_date,
                end_date,
                endpoint=endpoint,
                timeout=timeout,
                opener=opener,
            )
            api_calls += 1

            for _, catch in cluster:
                snapshot = (
                    extract_weather_snapshot(series, catch["caught_at"])
                    if series
                    else None
                )
                needs_moon = _has_missing_lunar(catch)
                lunar = (
                    calculate_moonrise_moonset(catch["caught_at"], lat, lon)
                    if needs_moon
                    else None
                )

                weather_kwargs: dict[str, Any] = {}
                if snapshot is not None:
                    weather_kwargs = {
                        "air_pressure_hpa": snapshot["air_pressure_hpa"],
                        "pressure_trend": snapshot["pressure_trend"],
                        "wind_direction": snapshot["wind_direction"],
                        "wind_speed_mph": snapshot["wind_speed_mph"],
                        "temperature_c": snapshot["temperature_c"],
                    }
                    weather_updated += 1
                else:
                    failed_weather += 1

                lunar_kwargs: dict[str, Any] = {}
                if lunar is not None and (
                    lunar["moonrise_at"] is not None or lunar["moonset_at"] is not None
                ):
                    lunar_kwargs = {
                        "moonrise_at": lunar["moonrise_at"],
                        "moonset_at": lunar["moonset_at"],
                    }
                    moon_updated += 1

                if weather_kwargs or lunar_kwargs:
                    update_catch(
                        catch_id=int(catch["id"]),
                        carp_type=str(catch["carp_type"]),
                        rod=str(catch["rod"]),
                        weight_grams=int(catch["weight_grams"]),
                        swim_name=str(catch["swim_name"]),
                        caught_at=str(catch["caught_at"]),
                        description=str(catch.get("description") or ""),
                        notes=str(catch.get("notes") or ""),
                        db_path=db_path,
                        **weather_kwargs,
                        **lunar_kwargs,
                    )

    return BackfillReport(
        total_candidates=len(candidates),
        weather_updated=weather_updated,
        moon_updated=moon_updated,
        failed_weather=failed_weather,
        skipped_no_location=skipped_no_location,
        unconfigured_lakes=tuple(sorted(unconfigured.values(), key=str.casefold)),
        api_calls=api_calls,
    )