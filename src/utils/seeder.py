"""Randomised demo data generator and guarded Test database seeder."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.database.env import LIVE_DB_PATH, TEST_DB_PATH, assert_not_live_db
from src.database.transfer_db import ImportReport, import_v2_bundle
from src.utils.moon import calculate_moon_details
from src.utils.transfer import CURRENT_FORMAT_VERSION

_DEMO_LAKES: dict[str, list[str]] = {
    "Willowbrook Pit": ["The Point", "Snag Bay", "Reed Bed", "Island Peg", "Shallow Spit"],
    "Meadow Mere": ["Car Park Swim", "Sunken Tree", "North Bank", "Lilies", "Windy Corner"],
    "Kingfisher Gravel": ["Deep Margin", "Gravel Bar", "Bayside", "Old Jetty", "Stump Peg"],
}

_DEMO_LAKE_COORDS: dict[str, tuple[float, float]] = {
    "Willowbrook Pit": (52.0406, -0.7594),
    "Meadow Mere": (52.1356, -0.8920),
    "Kingfisher Gravel": (51.9942, -0.6815),
}

_CARP_TYPES = ("Mirror", "Common")
_RODS = ("Left", "Middle", "Right")
_DEMO_BAITS = (
    "Cell Boilie",
    "Scopex Wafter",
    "Pink Pop-Up",
    "Sweetcorn",
    "Krill Boilie",
    "Tigernut",
    "Pacific Tuna Wafter",
    "Citruz Pop-Up",
)
_DEMO_RIGS = (
    "Ronnie Rig",
    "Blowback Rig",
    "Hinged Stiff Rig",
    "Slip-D Rig",
    "German Rig",
    "Chod Rig",
    "Solid PVA Bag",
)
_PRESSURE_TRENDS = ("Rising", "Falling", "Steady")
_WIND_DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
_CATCH_NOTES = (
    "Over a bed of hemp and crushed boilies",
    "Tight to the far margin snags",
    "Single hookbait on clear gravel spot",
    "Cast to showing fish at first light",
    "Steady take through dusk",
    "Picked up on a quiet afternoon spell",
)
_SESSION_NOTES = (
    "Overnighter with light southwest breeze",
    "Weekend 48hr session, fish showing early",
    "Quick 24hr trip after pressure drop",
    "Quiet night, moved swims at midday",
    "Warm afternoon, steady bites through dusk",
)


def _sample_moon_times(caught_dt: datetime, rng: random.Random) -> tuple[str, str]:
    """Generate plausible ISO-8601 UTC moonrise and moonset timestamps for the catch date."""
    day_start = caught_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    rise_dt = day_start + timedelta(hours=rng.randint(15, 22), minutes=rng.randint(0, 59))
    set_dt = rise_dt + timedelta(hours=rng.randint(8, 12), minutes=rng.randint(0, 59))
    return (
        f"{rise_dt.isoformat(timespec='seconds')}Z",
        f"{set_dt.isoformat(timespec='seconds')}Z",
    )


def generate_demo_bundle(
    session_count: int | None = None,
    rng_seed: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a fully randomised, schema-valid v2.1 JSON bundle of closed sessions.

    All sessions are historical (closed) so demos can start a new live session
    interactively. All weights are stored in canonical integer ``weight_grams``.
    """
    rng = random.Random(rng_seed)
    reference_now = (now or datetime.now(UTC)).replace(
        second=0, microsecond=0, tzinfo=None
    )
    total_sessions = session_count if session_count is not None else rng.randint(8, 12)

    # Space sessions backwards over the last ~6 months without overlapping
    cursor_end = reference_now - timedelta(days=rng.randint(2, 6))
    session_windows: list[tuple[datetime, datetime]] = []
    for _ in range(total_sessions):
        duration_hours = rng.choice((18, 24, 36, 48, 60))
        start_dt = cursor_end - timedelta(hours=duration_hours)
        session_windows.append((start_dt, cursor_end))
        gap_days = rng.randint(5, 16)
        cursor_end = start_dt - timedelta(days=gap_days)

    # Chronological order (oldest first)
    session_windows.reverse()

    lake_names = list(_DEMO_LAKES.keys())
    sessions_payload: list[dict[str, Any]] = []

    for idx, (start_dt, end_dt) in enumerate(session_windows, start=1):
        temp_sid = f"demo_sess_{idx:03d}"
        lake_name = rng.choice(lake_names)
        available_swims = _DEMO_LAKES[lake_name]

        # 1 or 2 swim stints per session
        stint_count = 2 if (end_dt - start_dt) >= timedelta(hours=24) and rng.random() < 0.45 else 1
        chosen_swims = rng.sample(available_swims, k=stint_count)

        stint_windows: list[tuple[str, datetime, datetime]] = []
        if stint_count == 1:
            stint_windows.append((chosen_swims[0], start_dt, end_dt))
        else:
            total_minutes = int((end_dt - start_dt).total_seconds() // 60)
            split_minutes = rng.randint(int(total_minutes * 0.35), int(total_minutes * 0.65))
            mid_dt = start_dt + timedelta(minutes=split_minutes)
            stint_windows.append((chosen_swims[0], start_dt, mid_dt))
            stint_windows.append((chosen_swims[1], mid_dt, end_dt))

        swim_stints_payload: list[dict[str, Any]] = []
        catches_payload: list[dict[str, Any]] = []

        for s_idx, (swim_name, stint_start, stint_end) in enumerate(stint_windows, start=1):
            temp_tid = f"{temp_sid}_stint_{s_idx:02d}"
            swim_stints_payload.append(
                {
                    "temp_stint_id": temp_tid,
                    "swim_name": swim_name,
                    "started_at": stint_start.isoformat(timespec="minutes"),
                    "ended_at": stint_end.isoformat(timespec="minutes"),
                }
            )

            # ~15% chance of a blank stint; otherwise 1–4 catches
            catch_count = 0 if rng.random() < 0.15 else rng.randint(1, 4)
            stint_minutes = max(2, int((stint_end - stint_start).total_seconds() // 60))

            catch_offsets = sorted(
                rng.randint(1, stint_minutes - 1) for _ in range(catch_count)
            )
            for offset_min in catch_offsets:
                caught_dt = stint_start + timedelta(minutes=offset_min)
                moon_info = calculate_moon_details(caught_dt)
                moonrise_at, moonset_at = _sample_moon_times(caught_dt, rng)

                # Realistic carp weight range: ~10 lb (4,536 g) to ~36 lb (16,329 g)
                weight_grams = rng.randint(4536, 16329)

                catches_payload.append(
                    {
                        "temp_stint_id": temp_tid,
                        "lake_name": lake_name,
                        "swim_name": swim_name,
                        "carp_type": rng.choice(_CARP_TYPES),
                        "rod": rng.choice(_RODS),
                        "weight_grams": weight_grams,
                        "caught_at": caught_dt.isoformat(timespec="minutes"),
                        "moon_illumination_pct": float(moon_info["illumination_pct"]),
                        "moon_phase": str(moon_info["phase_name"]),
                        "description": "",
                        "notes": rng.choice(_CATCH_NOTES),
                        "bait": rng.choice(_DEMO_BAITS),
                        "rig": rng.choice(_DEMO_RIGS),
                        "air_pressure_hpa": round(rng.uniform(992.0, 1032.0), 1),
                        "pressure_trend": rng.choice(_PRESSURE_TRENDS),
                        "wind_direction": rng.choice(_WIND_DIRECTIONS),
                        "wind_speed_mph": round(rng.uniform(2.0, 22.0), 1),
                        "temperature_c": round(rng.uniform(6.0, 24.0), 1),
                        "photo_key": None,
                        "moonrise_at": moonrise_at,
                        "moonset_at": moonset_at,
                    }
                )

        sessions_payload.append(
            {
                "temp_session_id": temp_sid,
                "lake_name": lake_name,
                "start_time": start_dt.isoformat(timespec="minutes"),
                "end_time": end_dt.isoformat(timespec="minutes"),
                "notes": rng.choice(_SESSION_NOTES),
                "swim_stints": swim_stints_payload,
                "catches": catches_payload,
            }
        )

    lake_locations_payload = [
        {"lake": lake, "latitude": lat, "longitude": lon}
        for lake, (lat, lon) in sorted(_DEMO_LAKE_COORDS.items())
    ]

    return {
        "format_version": CURRENT_FORMAT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "source": "fishing_tracker_pwa_demo_seeder",
        "lake_locations": lake_locations_payload,
        "sessions": sessions_payload,
    }


def seed_test_database(
    db_path: Path | str = TEST_DB_PATH,
    live_db_path: Path | str = LIVE_DB_PATH,
    session_count: int | None = None,
    rng_seed: int | None = None,
) -> ImportReport:
    """Replace all data in the Test database with freshly randomised demo sessions.

    Refuses to run if ``db_path`` resolves to the live database.
    """
    assert_not_live_db(db_path, live_db_path=live_db_path)
    bundle = generate_demo_bundle(session_count=session_count, rng_seed=rng_seed)
    return import_v2_bundle(bundle, mode="replace", db_path=db_path)