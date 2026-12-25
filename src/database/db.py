from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from src.database.connection import (
    is_schema_initialized,
    mark_schema_initialized,
    open_connection,
)
from src.database.env import LIVE_DB_PATH, TEST_DB_PATH, assert_not_live_db
from src.database.schema import (
    CATCHES_V21_COLUMNS as CATCHES_V21_COLUMNS,
)
from src.database.schema import (
    DBConnection,
    ensure_v21_schema,
)
from src.utils.moon import calculate_moon_details

DB_PATH = LIVE_DB_PATH

VALID_CARP_TYPES = ("Mirror", "Common")
VALID_RODS = ("Left", "Middle", "Right")

UK_TIMEZONE = ZoneInfo("Europe/London")
UK_SEASONS: tuple[str, ...] = ("Spring", "Summer", "Autumn", "Winter")
_CANONICAL_UK_SEASONS: dict[str, str] = {season.casefold(): season for season in UK_SEASONS}
_MONTH_TO_UK_SEASON: dict[int, str] = {
    3: "Spring",
    4: "Spring",
    5: "Spring",
    6: "Summer",
    7: "Summer",
    8: "Summer",
    9: "Autumn",
    10: "Autumn",
    11: "Autumn",
    12: "Winter",
    1: "Winter",
    2: "Winter",
}


def normalize_season_name(value: str) -> str:
    """Resolve a UK meteorological season label case-insensitively."""
    cleaned = value.strip()
    canonical = _CANONICAL_UK_SEASONS.get(cleaned.casefold())
    if canonical is None:
        valid_list = ", ".join(UK_SEASONS)
        raise ValueError(f"Unsupported season {value!r}; expected one of: {valid_list}.")
    return canonical


def uk_meteorological_season(ts_iso: str | datetime | None) -> str | None:
    """Map an ISO-8601 timestamp or datetime to its UK meteorological season (Europe/London)."""
    if ts_iso is None:
        return None
    if isinstance(ts_iso, datetime):
        dt = ts_iso
    elif isinstance(ts_iso, str):
        cleaned = ts_iso.strip()
        if not cleaned:
            return None
        try:
            dt = datetime.fromisoformat(cleaned)
        except ValueError:
            return None
    else:
        return None
    dt_utc = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return _MONTH_TO_UK_SEASON[dt_utc.astimezone(UK_TIMEZONE).month]

_ENVIRONMENT_FLOAT_COLUMNS: frozenset[str] = frozenset(
    {"air_pressure_hpa", "wind_speed_mph", "temperature_c"}
)
_ENVIRONMENT_UPDATE_COLUMNS: tuple[str, ...] = (
    "air_pressure_hpa",
    "pressure_trend",
    "wind_direction",
    "wind_speed_mph",
    "temperature_c",
    "moonrise_at",
    "moonset_at",
)
_ENVIRONMENT_UPDATE_COLUMN_SET: frozenset[str] = frozenset(_ENVIRONMENT_UPDATE_COLUMNS)

CatchSortBy = Literal["caught_at_desc", "caught_at_asc", "weight_desc"]
_CATCH_SORT_CLAUSES: dict[str, str] = {
    "caught_at_desc": "caught_at DESC, id DESC",
    "caught_at_asc": "caught_at ASC, id ASC",
    "weight_desc": "weight_grams DESC, caught_at DESC, id DESC",
}


def _validate_pagination(limit: int | None, offset: int) -> tuple[int | None, int]:
    """Validate pagination bounds, rejecting booleans and negative values."""
    if isinstance(offset, bool):
        raise ValueError("offset must be a non-negative integer.")
    try:
        offset_int = int(offset)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid offset: {offset!r}") from exc
    if offset_int < 0:
        raise ValueError("offset must be greater than or equal to 0.")

    if limit is None:
        return None, offset_int

    if isinstance(limit, bool):
        raise ValueError("limit must be a non-negative integer.")
    try:
        limit_int = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid limit: {limit!r}") from exc
    if limit_int < 0:
        raise ValueError("limit must be greater than or equal to 0.")

    return limit_int, offset_int


def _build_pagination_clause(limit: int | None, offset: int) -> tuple[str, list[int]]:
    """Validate limit/offset and return a SQLite-compatible LIMIT/OFFSET clause and bind params."""
    limit_int, offset_int = _validate_pagination(limit, offset)
    if limit_int is None:
        if offset_int > 0:
            return "LIMIT -1 OFFSET ?", [offset_int]
        return "", []
    return "LIMIT ? OFFSET ?", [limit_int, offset_int]


def _normalize_optional_text(value: str | None) -> str | None:
    """Strip whitespace from optional text fields, converting blank strings to None."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _dedupe_clean_values(values: list[str | None]) -> list[str]:
    """Trim whitespace, drop blanks, deduplicate case-insensitively, and sort alphabetically."""
    seen: dict[str, str] = {}
    for raw in values:
        cleaned = _normalize_optional_text(raw)
        if cleaned is None:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen[key] = cleaned
    return sorted(seen.values(), key=str.casefold)


def _resolve_target_path(db_path: Path | str | None) -> Path:
    return Path(db_path) if db_path is not None else DB_PATH

def get_connection(
    db_path: Path | str | None = None,
) -> DBConnection:
    """Open a database connection routed to Turso (Live + configured) or local SQLite."""
    target = _resolve_target_path(db_path)
    return open_connection(target, live_db_path=LIVE_DB_PATH)


def init_db(db_path: Path | str | None = None, *, force: bool = False) -> None:
    """Create v2.1 tables/indexes and idempotently migrate existing v2.0 databases."""
    target = _resolve_target_path(db_path)
    if not force and is_schema_initialized(target, live_db_path=LIVE_DB_PATH):
        return

    with closing(get_connection(target)) as conn:
        with conn:
            ensure_v21_schema(conn)

    mark_schema_initialized(target, live_db_path=LIVE_DB_PATH)


def clear_test_database(
    db_path: Path | str = TEST_DB_PATH,
    live_db_path: Path | str = LIVE_DB_PATH,
) -> None:
    """Delete all rows from the test database while preserving its schema.

    Refuses to run if ``db_path`` resolves to the live database.
    """
    assert_not_live_db(db_path, live_db_path=live_db_path)
    init_db(db_path)
    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute("DELETE FROM catches;")
            conn.execute("DELETE FROM swim_stints;")
            conn.execute("DELETE FROM sessions;")
            conn.execute("DELETE FROM lake_locations;")


# --- Session & Swim Stint Lifecycle ---

def start_session(
    lake_name: str,
    starting_swim: str,
    start_time: str | None = None,
    notes: str = "",
    db_path: Path | str | None = None,
) -> int:
    """Start a new session and open its initial swim stint."""
    ts = start_time or datetime.now().isoformat(timespec="minutes")
    with closing(get_connection(db_path)) as conn:
        with conn:
            active = conn.execute(
                "SELECT id FROM sessions WHERE end_time IS NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if active:
                conn.execute(
                    "UPDATE swim_stints SET ended_at = ? WHERE session_id = ? AND ended_at IS NULL",
                    (ts, active["id"]),
                )
                conn.execute(
                    "UPDATE sessions SET end_time = ? WHERE id = ? AND end_time IS NULL",
                    (ts, active["id"]),
                )

            cur = conn.execute(
                "INSERT INTO sessions (lake_name, start_time, notes) VALUES (?, ?, ?)",
                (lake_name.strip(), ts, notes.strip()),
            )
            session_id = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO swim_stints (session_id, swim_name, started_at) VALUES (?, ?, ?)",
                (session_id, starting_swim.strip(), ts),
            )
            return session_id


def get_active_session(db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Return the active session merged with its current open swim stint, if any."""
    with closing(get_connection(db_path)) as conn:
        session = conn.execute(
            "SELECT * FROM sessions WHERE end_time IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not session:
            return None

        stint = conn.execute(
            """
            SELECT * FROM swim_stints
            WHERE session_id = ? AND ended_at IS NULL
            ORDER BY id DESC LIMIT 1
            """,
            (session["id"],),
        ).fetchone()

        result = dict(session)
        result["active_stint"] = dict(stint) if stint else None
        return result


def switch_swim(
    session_id: int,
    new_swim_name: str,
    switched_at: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Close the current open swim stint at switched_at and open a new stint."""
    ts = switched_at or datetime.now().isoformat(timespec="minutes")
    clean_swim = new_swim_name.strip()

    with closing(get_connection(db_path)) as conn:
        with conn:
            current_stint = conn.execute(
                """
                SELECT * FROM swim_stints
                WHERE session_id = ? AND ended_at IS NULL
                ORDER BY id DESC LIMIT 1
                """,
                (session_id,),
            ).fetchone()

            if current_stint:
                if ts < current_stint["started_at"]:
                    raise ValueError(
                        f"Switch time ({ts}) cannot be earlier than current swim start ({current_stint['started_at']})."
                    )
                conn.execute(
                    "UPDATE swim_stints SET ended_at = ? WHERE id = ?",
                    (ts, current_stint["id"]),
                )

            cur = conn.execute(
                "INSERT INTO swim_stints (session_id, swim_name, started_at) VALUES (?, ?, ?)",
                (session_id, clean_swim, ts),
            )
            return int(cur.lastrowid)


def end_session(
    session_id: int,
    end_time: str | None = None,
    db_path: Path | str | None = None,
) -> None:
    """Close an active session and its currently open swim stint."""
    ts = end_time or datetime.now().isoformat(timespec="minutes")
    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute(
                "UPDATE swim_stints SET ended_at = ? WHERE session_id = ? AND ended_at IS NULL",
                (ts, session_id),
            )
            conn.execute(
                "UPDATE sessions SET end_time = ? WHERE id = ? AND end_time IS NULL",
                (ts, session_id),
            )


def get_session_by_id(session_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Return a single session row by ID, or None if not found."""
    with closing(get_connection(db_path)) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None


def get_stint_by_id(stint_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Return a single swim stint row by ID, or None if not found."""
    with closing(get_connection(db_path)) as conn:
        row = conn.execute("SELECT * FROM swim_stints WHERE id = ?", (stint_id,)).fetchone()
        return dict(row) if row else None


def get_catch_by_id(catch_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Return a single catch row by ID, or None if not found."""
    with closing(get_connection(db_path)) as conn:
        row = conn.execute("SELECT * FROM catches WHERE id = ?", (catch_id,)).fetchone()
        return dict(row) if row else None


def get_previous_stint(
    session_id: int,
    excluding_stint_id: int,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Return the most recent earlier swim stint in a session before excluding_stint_id."""
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            """
            SELECT * FROM swim_stints
            WHERE session_id = ? AND id != ?
            ORDER BY started_at DESC, id DESC
            LIMIT 1
            """,
            (session_id, excluding_stint_id),
        ).fetchone()
        return dict(row) if row else None


def update_session(
    session_id: int,
    lake_name: str,
    start_time: str,
    end_time: str | None = None,
    notes: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Update an existing session's lake, timestamps, and notes."""
    clean_lake = lake_name.strip()
    if not clean_lake:
        raise ValueError("Lake name cannot be empty.")
    if end_time and end_time < start_time:
        raise ValueError("End time cannot be earlier than start time.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            cur = conn.execute(
                """
                UPDATE sessions
                SET lake_name = ?, start_time = ?, end_time = ?, notes = ?
                WHERE id = ?
                """,
                (clean_lake, start_time, end_time or None, notes.strip(), session_id),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Session {session_id} not found.")
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            assert row is not None
            return dict(row)


def delete_session(
    session_id: int,
    db_path: Path | str | None = None,
) -> dict[str, int]:
    """Delete a session and its child stints and catches. Returns deleted counts."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            existing = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not existing:
                raise LookupError(f"Session {session_id} not found.")

            catches_deleted = conn.execute(
                "DELETE FROM catches WHERE session_id = ?",
                (session_id,),
            ).rowcount
            stints_deleted = conn.execute(
                "DELETE FROM swim_stints WHERE session_id = ?",
                (session_id,),
            ).rowcount
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

            return {
                "sessions": 1,
                "swim_stints": int(stints_deleted),
                "catches": int(catches_deleted),
            }


def update_swim_stint(
    stint_id: int,
    swim_name: str,
    started_at: str,
    ended_at: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Update a swim stint's name and time window."""
    clean_swim = swim_name.strip()
    if not clean_swim:
        raise ValueError("Swim name cannot be empty.")
    if ended_at and ended_at < started_at:
        raise ValueError("Stint end time cannot be earlier than start time.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            cur = conn.execute(
                """
                UPDATE swim_stints
                SET swim_name = ?, started_at = ?, ended_at = ?
                WHERE id = ?
                """,
                (clean_swim, started_at, ended_at or None, stint_id),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Swim stint {stint_id} not found.")
            row = conn.execute("SELECT * FROM swim_stints WHERE id = ?", (stint_id,)).fetchone()
            assert row is not None
            return dict(row)


def delete_swim_stint(
    stint_id: int,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Delete a swim stint and its catches. If active, reopen the previous stint if one exists."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            stint = conn.execute("SELECT * FROM swim_stints WHERE id = ?", (stint_id,)).fetchone()
            if not stint:
                raise LookupError(f"Swim stint {stint_id} not found.")

            session_id = int(stint["session_id"])
            was_active = stint["ended_at"] is None

            catches_deleted = conn.execute(
                "DELETE FROM catches WHERE swim_stint_id = ?",
                (stint_id,),
            ).rowcount
            conn.execute("DELETE FROM swim_stints WHERE id = ?", (stint_id,))

            restored_stint: dict[str, Any] | None = None
            if was_active:
                prev = conn.execute(
                    """
                    SELECT * FROM swim_stints
                    WHERE session_id = ?
                    ORDER BY started_at DESC, id DESC
                    LIMIT 1
                    """,
                    (session_id,),
                ).fetchone()
                if prev:
                    conn.execute(
                        "UPDATE swim_stints SET ended_at = NULL WHERE id = ?",
                        (prev["id"],),
                    )
                    restored_row = conn.execute(
                        "SELECT * FROM swim_stints WHERE id = ?",
                        (prev["id"],),
                    ).fetchone()
                    restored_stint = dict(restored_row) if restored_row else None

            return {
                "deleted_stint_id": stint_id,
                "session_id": session_id,
                "was_active": was_active,
                "catches_deleted": int(catches_deleted),
                "restored_stint": restored_stint,
            }


def get_session_stints(
    session_id: int,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return all swim stints for a session in chronological order."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT * FROM swim_stints
            WHERE session_id = ?
            ORDER BY started_at ASC, id ASC
            """,
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_all_swim_stints(
    lake_name: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return all swim stints joined with their session's lake_name in chronological order."""
    clean_lake = _normalize_optional_text(lake_name)
    with closing(get_connection(db_path)) as conn:
        if clean_lake is not None:
            rows = conn.execute(
                """
                SELECT st.*, s.lake_name
                FROM swim_stints st
                JOIN sessions s ON s.id = st.session_id
                WHERE LOWER(TRIM(s.lake_name)) = LOWER(TRIM(?))
                ORDER BY st.started_at ASC, st.id ASC
                """,
                (clean_lake,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT st.*, s.lake_name
                FROM swim_stints st
                JOIN sessions s ON s.id = st.session_id
                ORDER BY st.started_at ASC, st.id ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def find_stint_for_timestamp(
    session_id: int,
    caught_at_iso: str,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Find which swim stint in the session covers the given catch timestamp."""
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            """
            SELECT * FROM swim_stints
            WHERE session_id = ?
              AND started_at <= ?
              AND (ended_at IS NULL OR ? < ended_at)
            ORDER BY started_at DESC, id DESC
            LIMIT 1
            """,
            (session_id, caught_at_iso, caught_at_iso),
        ).fetchone()
        return dict(row) if row else None


# --- Catch Logging, Editing, Deletion & Lookup Helpers ---

def log_catch(
    session_id: int,
    lake_name: str,
    swim_name: str,
    carp_type: str,
    rod: str,
    weight_grams: int,
    caught_at: str | None = None,
    swim_stint_id: int | None = None,
    moon_illumination_pct: float | None = None,
    moon_phase: str | None = None,
    description: str = "",
    notes: str = "",
    db_path: Path | str | None = None,
    *,
    bait: str | None = None,
    rig: str | None = None,
    air_pressure_hpa: float | None = None,
    pressure_trend: str | None = None,
    wind_direction: str | None = None,
    wind_speed_mph: float | None = None,
    temperature_c: float | None = None,
    photo_key: str | None = None,
    moonrise_at: str | None = None,
    moonset_at: str | None = None,
) -> int:
    """Insert a carp catch record with automatic moon illumination % and phase."""
    ts = caught_at or datetime.now().isoformat(timespec="minutes")
    if moon_illumination_pct is None or moon_phase is None:
        moon_info = calculate_moon_details(datetime.fromisoformat(ts))
        moon_illumination_pct = moon_info["illumination_pct"]
        moon_phase = moon_info["phase_name"]

    with closing(get_connection(db_path)) as conn:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO catches (
                    session_id, swim_stint_id, lake_name, swim_name,
                    carp_type, rod, weight_grams, caught_at,
                    moon_illumination_pct, moon_phase, description, notes,
                    bait, rig, air_pressure_hpa, pressure_trend,
                    wind_direction, wind_speed_mph, temperature_c,
                    photo_key, moonrise_at, moonset_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    swim_stint_id,
                    lake_name.strip(),
                    swim_name.strip(),
                    carp_type,
                    rod,
                    int(weight_grams),
                    ts,
                    float(moon_illumination_pct),
                    moon_phase,
                    description.strip(),
                    notes.strip(),
                    _normalize_optional_text(bait),
                    _normalize_optional_text(rig),
                    float(air_pressure_hpa) if air_pressure_hpa is not None else None,
                    _normalize_optional_text(pressure_trend),
                    _normalize_optional_text(wind_direction),
                    float(wind_speed_mph) if wind_speed_mph is not None else None,
                    float(temperature_c) if temperature_c is not None else None,
                    _normalize_optional_text(photo_key),
                    _normalize_optional_text(moonrise_at),
                    _normalize_optional_text(moonset_at),
                ),
            )
            return int(cur.lastrowid)


def update_catch(
    catch_id: int,
    carp_type: str,
    rod: str,
    weight_grams: int,
    swim_name: str,
    caught_at: str,
    description: str = "",
    notes: str = "",
    swim_stint_id: int | None = ...,  # type: ignore[assignment]
    db_path: Path | str | None = None,
    *,
    bait: str | None = ...,  # type: ignore[assignment]
    rig: str | None = ...,  # type: ignore[assignment]
    air_pressure_hpa: float | None = ...,  # type: ignore[assignment]
    pressure_trend: str | None = ...,  # type: ignore[assignment]
    wind_direction: str | None = ...,  # type: ignore[assignment]
    wind_speed_mph: float | None = ...,  # type: ignore[assignment]
    temperature_c: float | None = ...,  # type: ignore[assignment]
    photo_key: str | None = ...,  # type: ignore[assignment]
    moonrise_at: str | None = ...,  # type: ignore[assignment]
    moonset_at: str | None = ...,  # type: ignore[assignment]
) -> dict[str, Any]:
    """Update an existing catch, recalculating moon data when caught_at changes.

    Returns a dict with ``catch`` and optional ``stint_mismatch`` when ``caught_at``
    falls inside a different stint in the same session.
    """
    if carp_type not in VALID_CARP_TYPES:
        raise ValueError(f"Invalid carp_type: {carp_type}")
    if rod not in VALID_RODS:
        raise ValueError(f"Invalid rod: {rod}")
    if int(weight_grams) <= 0:
        raise ValueError("Weight must be greater than zero.")
    clean_swim = swim_name.strip()
    if not clean_swim:
        raise ValueError("Swim name cannot be empty.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            existing_row = conn.execute(
                "SELECT * FROM catches WHERE id = ?",
                (catch_id,),
            ).fetchone()
            if not existing_row:
                raise LookupError(f"Catch {catch_id} not found.")
            existing = dict(existing_row)

            timestamp_changed = caught_at != existing["caught_at"]
            if timestamp_changed:
                moon_info = calculate_moon_details(datetime.fromisoformat(caught_at))
                moon_illum = float(moon_info["illumination_pct"])
                moon_phase = str(moon_info["phase_name"])
            else:
                moon_illum = float(existing["moon_illumination_pct"])
                moon_phase = str(existing["moon_phase"])

            target_stint_id = (
                existing["swim_stint_id"] if swim_stint_id is ... else swim_stint_id
            )
            target_bait = existing["bait"] if bait is ... else _normalize_optional_text(bait)
            target_rig = existing["rig"] if rig is ... else _normalize_optional_text(rig)
            target_pressure = (
                existing["air_pressure_hpa"]
                if air_pressure_hpa is ...
                else (float(air_pressure_hpa) if air_pressure_hpa is not None else None)
            )
            target_pressure_trend = (
                existing["pressure_trend"]
                if pressure_trend is ...
                else _normalize_optional_text(pressure_trend)
            )
            target_wind_dir = (
                existing["wind_direction"]
                if wind_direction is ...
                else _normalize_optional_text(wind_direction)
            )
            target_wind_speed = (
                existing["wind_speed_mph"]
                if wind_speed_mph is ...
                else (float(wind_speed_mph) if wind_speed_mph is not None else None)
            )
            target_temp = (
                existing["temperature_c"]
                if temperature_c is ...
                else (float(temperature_c) if temperature_c is not None else None)
            )
            target_photo_key = (
                existing["photo_key"]
                if photo_key is ...
                else _normalize_optional_text(photo_key)
            )
            target_moonrise = (
                existing["moonrise_at"]
                if moonrise_at is ...
                else _normalize_optional_text(moonrise_at)
            )
            target_moonset = (
                existing["moonset_at"]
                if moonset_at is ...
                else _normalize_optional_text(moonset_at)
            )

            conn.execute(
                """
                UPDATE catches
                SET swim_stint_id = ?,
                    swim_name = ?,
                    carp_type = ?,
                    rod = ?,
                    weight_grams = ?,
                    caught_at = ?,
                    moon_illumination_pct = ?,
                    moon_phase = ?,
                    description = ?,
                    notes = ?,
                    bait = ?,
                    rig = ?,
                    air_pressure_hpa = ?,
                    pressure_trend = ?,
                    wind_direction = ?,
                    wind_speed_mph = ?,
                    temperature_c = ?,
                    photo_key = ?,
                    moonrise_at = ?,
                    moonset_at = ?
                WHERE id = ?
                """,
                (
                    target_stint_id,
                    clean_swim,
                    carp_type,
                    rod,
                    int(weight_grams),
                    caught_at,
                    moon_illum,
                    moon_phase,
                    description.strip(),
                    notes.strip(),
                    target_bait,
                    target_rig,
                    target_pressure,
                    target_pressure_trend,
                    target_wind_dir,
                    target_wind_speed,
                    target_temp,
                    target_photo_key,
                    target_moonrise,
                    target_moonset,
                    catch_id,
                ),
            )

            updated_row = conn.execute(
                "SELECT * FROM catches WHERE id = ?",
                (catch_id,),
            ).fetchone()
            assert updated_row is not None
            updated = dict(updated_row)

            matched_stint_row = conn.execute(
                """
                SELECT * FROM swim_stints
                WHERE session_id = ?
                  AND started_at <= ?
                  AND (ended_at IS NULL OR ? < ended_at)
                ORDER BY started_at DESC, id DESC
                LIMIT 1
                """,
                (int(existing["session_id"]), caught_at, caught_at),
            ).fetchone()
            matched_stint = dict(matched_stint_row) if matched_stint_row else None

    stint_mismatch: dict[str, Any] | None = None
    if matched_stint and (
        matched_stint["id"] != updated["swim_stint_id"]
        or matched_stint["swim_name"] != updated["swim_name"]
    ):
        stint_mismatch = matched_stint

    return {
        "catch": updated,
        "stint_mismatch": stint_mismatch,
    }


def batch_update_catch_environments(
    updates: Sequence[Mapping[str, Any]],
    db_path: Path | str | None = None,
) -> int:
    """Batch-update automated weather/lunar columns in one transaction, preserving omitted fields."""
    normalized_ops: list[tuple[str, tuple[Any, ...]]] = []
    for item in updates:
        if not isinstance(item, Mapping):
            raise ValueError("Each environment update entry must be a mapping.")
        if "catch_id" not in item:
            raise ValueError("Each environment update entry must include 'catch_id'.")
        raw_id = item["catch_id"]
        if isinstance(raw_id, bool):
            raise ValueError("catch_id must be an integer.")
        try:
            catch_id = int(raw_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid catch_id: {raw_id!r}") from exc

        unknown_keys = sorted(
            str(k)
            for k in item.keys()
            if k != "catch_id" and k not in _ENVIRONMENT_UPDATE_COLUMN_SET
        )
        if unknown_keys:
            raise ValueError(
                f"Disallowed column(s) in environment update: {', '.join(unknown_keys)}"
            )

        set_clauses: list[str] = []
        params: list[Any] = []
        for col in _ENVIRONMENT_UPDATE_COLUMNS:
            if col not in item:
                continue
            val = item[col]
            if col in _ENVIRONMENT_FLOAT_COLUMNS:
                if isinstance(val, bool):
                    raise ValueError(f"Invalid numeric value for {col}: {val!r}")
                clean_val: Any = float(val) if val is not None else None
            else:
                clean_val = _normalize_optional_text(val) if val is not None else None
            set_clauses.append(f"{col} = ?")
            params.append(clean_val)

        if not set_clauses:
            continue

        sql = f"UPDATE catches SET {', '.join(set_clauses)} WHERE id = ?"
        params.append(catch_id)
        normalized_ops.append((sql, tuple(params)))

    if not normalized_ops:
        return 0

    updated_rows = 0
    with closing(get_connection(db_path)) as conn:
        with conn:
            for sql, params in normalized_ops:
                cur = conn.execute(sql, params)
                if cur.rowcount and cur.rowcount > 0:
                    updated_rows += int(cur.rowcount)
    return updated_rows

def delete_catch(
    catch_id: int,
    db_path: Path | str | None = None,
) -> int:
    """Delete a single catch record by ID."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cur = conn.execute("DELETE FROM catches WHERE id = ?", (catch_id,))
            if cur.rowcount == 0:
                raise LookupError(f"Catch {catch_id} not found.")
            return int(cur.rowcount)

def get_photo_keys_for_session(
    session_id: int,
    db_path: Path | str | None = None,
) -> list[str]:
    """Return unique non-empty photo_key values attached to catches in a session."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT photo_key FROM catches
            WHERE session_id = ? AND photo_key IS NOT NULL
            ORDER BY id ASC
            """,
            (session_id,),
        ).fetchall()
    cleaned = [
        key
        for row in rows
        if (key := _normalize_optional_text(row["photo_key"])) is not None
    ]
    return list(dict.fromkeys(cleaned))


def get_photo_keys_for_stint(
    stint_id: int,
    db_path: Path | str | None = None,
) -> list[str]:
    """Return unique non-empty photo_key values attached to catches in a swim stint."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT photo_key FROM catches
            WHERE swim_stint_id = ? AND photo_key IS NOT NULL
            ORDER BY id ASC
            """,
            (stint_id,),
        ).fetchall()
    cleaned = [
        key
        for row in rows
        if (key := _normalize_optional_text(row["photo_key"])) is not None
    ]
    return list(dict.fromkeys(cleaned))


def is_photo_key_in_use(
    photo_key: str,
    db_path: Path | str | None = None,
) -> bool:
    """Return True if any catch row currently references ``photo_key``."""
    clean_key = _normalize_optional_text(photo_key)
    if clean_key is None:
        return False
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            "SELECT 1 FROM catches WHERE photo_key = ? LIMIT 1",
            (clean_key,),
        ).fetchone()
    return row is not None

def get_all_sessions(
    db_path: Path | str | None = None,
    *,
    lake_name: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Return sessions newest first with catch counts, PB, photo count, and distinct swims fished."""
    pagination_sql, pagination_params = _build_pagination_clause(limit, offset)
    clauses: list[str] = []
    params: list[Any] = []
    if clean_lake := _normalize_optional_text(lake_name):
        clauses.append("LOWER(TRIM(s.lake_name)) = LOWER(TRIM(?))")
        params.append(clean_lake)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT
            s.*,
            COALESCE(c_agg.total_catches, 0) AS total_catches,
            COALESCE(c_agg.mirror_count, 0) AS mirror_count,
            COALESCE(c_agg.common_count, 0) AS common_count,
            c_agg.pb_weight_grams AS pb_weight_grams,
            COALESCE(c_agg.photo_count, 0) AS photo_count,
            COALESCE(st_agg.swims_fished, 0) AS swims_fished
        FROM sessions s
        LEFT JOIN (
            SELECT
                session_id,
                COUNT(id) AS total_catches,
                COALESCE(SUM(CASE WHEN carp_type = 'Mirror' THEN 1 ELSE 0 END), 0) AS mirror_count,
                COALESCE(SUM(CASE WHEN carp_type = 'Common' THEN 1 ELSE 0 END), 0) AS common_count,
                MAX(weight_grams) AS pb_weight_grams,
                COALESCE(
                    SUM(CASE WHEN photo_key IS NOT NULL AND TRIM(photo_key) != '' THEN 1 ELSE 0 END),
                    0
                ) AS photo_count
            FROM catches
            GROUP BY session_id
        ) c_agg ON c_agg.session_id = s.id
        LEFT JOIN (
            SELECT
                session_id,
                COUNT(DISTINCT TRIM(swim_name)) AS swims_fished
            FROM swim_stints
            GROUP BY session_id
        ) st_agg ON st_agg.session_id = s.id
        {where_sql}
        ORDER BY s.start_time DESC, s.id DESC
        {pagination_sql}
    """
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(sql, [*params, *pagination_params]).fetchall()
        return [dict(r) for r in rows]


def count_sessions(
    *,
    lake_name: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Return total number of sessions, optionally filtered case-insensitively by lake_name."""
    clauses: list[str] = []
    params: list[Any] = []
    if clean_lake := _normalize_optional_text(lake_name):
        clauses.append("LOWER(TRIM(lake_name)) = LOWER(TRIM(?))")
        params.append(clean_lake)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT COUNT(*) AS cnt FROM sessions {where_sql}"
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(sql, params).fetchone()
        return int(row["cnt"]) if row else 0


def get_known_lakes(db_path: Path | str | None = None) -> list[str]:
    """Return distinct lake names sorted alphabetically."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT lake_name FROM (
                SELECT lake_name FROM sessions
                UNION
                SELECT lake_name FROM catches
            )
            ORDER BY lake_name ASC
            """
        ).fetchall()
        return [r["lake_name"] for r in rows]


def get_swims_for_lake(
    lake_name: str | None = None,
    db_path: Path | str | None = None,
) -> list[str]:
    """Return distinct swim names (optionally scoped to a specific lake)."""
    with closing(get_connection(db_path)) as conn:
        if lake_name:
            rows = conn.execute(
                """
                SELECT DISTINCT swim_name FROM (
                    SELECT st.swim_name
                    FROM swim_stints st
                    JOIN sessions s ON s.id = st.session_id
                    WHERE s.lake_name = ?
                    UNION
                    SELECT swim_name FROM catches WHERE lake_name = ?
                )
                ORDER BY swim_name ASC
                """,
                (lake_name, lake_name),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT DISTINCT swim_name FROM (
                    SELECT swim_name FROM swim_stints
                    UNION
                    SELECT swim_name FROM catches
                )
                ORDER BY swim_name ASC
                """
            ).fetchall()
        return [r["swim_name"] for r in rows]


def _fetch_all_swims_by_lake(conn: DBConnection) -> dict[str, list[str]]:
    """Return all known lakes mapped to sorted distinct swim names using a single query."""
    rows = conn.execute(
        """
        SELECT DISTINCT lake_name, swim_name FROM (
            SELECT s.lake_name AS lake_name, st.swim_name AS swim_name
            FROM sessions s
            LEFT JOIN swim_stints st ON st.session_id = s.id
            UNION
            SELECT lake_name, swim_name FROM catches
        )
        ORDER BY lake_name ASC, swim_name ASC
        """
    ).fetchall()
    swims_by_lake: dict[str, list[str]] = {}
    for row in rows:
        lake = str(row["lake_name"])
        swim = row["swim_name"]
        bucket = swims_by_lake.setdefault(lake, [])
        if swim is not None:
            bucket.append(str(swim))
    return swims_by_lake


def get_all_swims_by_lake(
    db_path: Path | str | None = None,
) -> dict[str, list[str]]:
    """Return every known lake mapped to its sorted distinct swim names in one query."""
    with closing(get_connection(db_path)) as conn:
        return _fetch_all_swims_by_lake(conn)


def get_tackle_options(db_path: Path | str | None = None) -> dict[str, Any]:
    """Return lakes, swims-by-lake, all swims, baits, and rigs in a single DB connection."""
    with closing(get_connection(db_path)) as conn:
        swims_by_lake = _fetch_all_swims_by_lake(conn)
        tackle_rows = conn.execute(
            """
            SELECT bait, rig FROM catches
            WHERE bait IS NOT NULL OR rig IS NOT NULL
            ORDER BY id ASC
            """
        ).fetchall()
    lakes = sorted(swims_by_lake.keys())
    all_swims = sorted({swim for swims in swims_by_lake.values() for swim in swims})
    return {
        "lakes": lakes,
        "swims_by_lake": swims_by_lake,
        "all_swims": all_swims,
        "baits": _dedupe_clean_values([r["bait"] for r in tackle_rows]),
        "rigs": _dedupe_clean_values([r["rig"] for r in tackle_rows]),
    }


def get_catch_match_keys(
    db_path: Path | str | None = None,
) -> set[tuple[str, int, str, str]]:
    """Return canonical 4-field catch duplicate keys using a lightweight 4-column query."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            "SELECT caught_at, weight_grams, carp_type, rod FROM catches"
        ).fetchall()
    return {
        (
            str(r["caught_at"]).strip(),
            int(r["weight_grams"]),
            str(r["carp_type"]).strip(),
            str(r["rod"]).strip(),
        )
        for r in rows
    }


def get_known_baits(db_path: Path | str | None = None) -> list[str]:
    """Return distinct non-empty bait names, trimmed and deduplicated case-insensitively."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            "SELECT bait FROM catches WHERE bait IS NOT NULL ORDER BY id ASC"
        ).fetchall()
        return _dedupe_clean_values([r["bait"] for r in rows])


def get_known_rigs(db_path: Path | str | None = None) -> list[str]:
    """Return distinct non-empty rig names, trimmed and deduplicated case-insensitively."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            "SELECT rig FROM catches WHERE rig IS NOT NULL ORDER BY id ASC"
        ).fetchall()
        return _dedupe_clean_values([r["rig"] for r in rows])


def upsert_lake_location(
    lake: str,
    latitude: float,
    longitude: float,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Insert or update privacy-safe coordinates for a lake."""
    clean_lake = lake.strip()
    if not clean_lake:
        raise ValueError("Lake name cannot be empty.")
    lat = float(latitude)
    lon = float(longitude)
    if not (-90.0 <= lat <= 90.0):
        raise ValueError("Latitude must be between -90 and 90.")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError("Longitude must be between -180 and 180.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO lake_locations (lake, latitude, longitude)
                VALUES (?, ?, ?)
                ON CONFLICT(lake) DO UPDATE SET
                    latitude = excluded.latitude,
                    longitude = excluded.longitude
                """,
                (clean_lake, lat, lon),
            )
            row = conn.execute(
                "SELECT lake, latitude, longitude FROM lake_locations WHERE lake = ?",
                (clean_lake,),
            ).fetchone()
            assert row is not None
            return dict(row)


def get_lake_location(
    lake: str,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Return stored coordinates for a lake, or None if not configured."""
    clean_lake = lake.strip()
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            "SELECT lake, latitude, longitude FROM lake_locations WHERE lake = ?",
            (clean_lake,),
        ).fetchone()
        return dict(row) if row else None


def get_all_lake_locations(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return all configured lake locations sorted alphabetically by lake name."""
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(
            "SELECT lake, latitude, longitude FROM lake_locations ORDER BY lake ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def delete_lake_location(
    lake: str,
    db_path: Path | str | None = None,
) -> int:
    """Delete a lake location entry by lake name."""
    clean_lake = lake.strip()
    with closing(get_connection(db_path)) as conn:
        with conn:
            cur = conn.execute(
                "DELETE FROM lake_locations WHERE lake = ?",
                (clean_lake,),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Lake location '{clean_lake}' not found.")
            return int(cur.rowcount)


def get_catches_missing_environment(
    lake_name: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return catches missing any weather field or missing both moonrise_at and moonset_at."""
    clauses = [
        """(
            air_pressure_hpa IS NULL
            OR pressure_trend IS NULL
            OR wind_direction IS NULL
            OR wind_speed_mph IS NULL
            OR temperature_c IS NULL
            OR (moonrise_at IS NULL AND moonset_at IS NULL)
        )"""
    ]
    params: list[Any] = []
    if lake_name:
        clauses.append("lake_name = ?")
        params.append(lake_name.strip())

    where_sql = " AND ".join(clauses)
    sql = f"""
        SELECT * FROM catches
        WHERE {where_sql}
        ORDER BY lake_name ASC, caught_at ASC, id ASC
    """
    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def _merge_filter_values(
    single: str | None,
    plural: Sequence[str] | None,
) -> list[str]:
    """Merge optional singular and plural string filters, trimming blanks and deduping case-insensitively."""
    raw: list[str] = []
    if single is not None:
        raw.append(single)
    if plural is not None:
        if isinstance(plural, str):
            raw.append(plural)
        else:
            raw.extend(plural)
    merged: list[str] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = _normalize_optional_text(item)
        if cleaned is None:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            merged.append(cleaned)
    return merged


def _append_ci_text_filter(
    clauses: list[str],
    params: list[Any],
    column: str,
    values: list[str],
) -> None:
    """Append a parameterized case-insensitive equality or IN(...) SQL predicate."""
    if not values:
        return
    if len(values) == 1:
        clauses.append(f"LOWER(TRIM({column})) = LOWER(TRIM(?))")
        params.append(values[0])
        return
    placeholders = ", ".join("LOWER(TRIM(?))" for _ in values)
    clauses.append(f"LOWER(TRIM({column})) IN ({placeholders})")
    params.extend(values)


def _resolve_season_filter(
    season: str | None,
    seasons: Sequence[str] | None,
) -> frozenset[str] | None:
    """Merge and validate optional singular/plural UK season filters."""
    merged = _merge_filter_values(season, seasons)
    if not merged:
        return None
    return frozenset(normalize_season_name(item) for item in merged)


def _build_catch_filter_clauses(
    *,
    session_id: int | None = None,
    lake_name: str | None = None,
    swim_name: str | None = None,
    carp_type: str | None = None,
    rod: str | None = None,
    moon_phase: str | None = None,
    min_grams: int | None = None,
    max_grams: int | None = None,
    bait: str | None = None,
    rig: str | None = None,
    pressure_trend: str | None = None,
    wind_direction: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    inclusive_weight: bool = False,
    has_photo: bool | None = None,
    lake_names: Sequence[str] | None = None,
    swim_names: Sequence[str] | None = None,
    carp_types: Sequence[str] | None = None,
    rods: Sequence[str] | None = None,
    baits: Sequence[str] | None = None,
    rigs: Sequence[str] | None = None,
    moon_phases: Sequence[str] | None = None,
    pressure_trends: Sequence[str] | None = None,
    wind_directions: Sequence[str] | None = None,
) -> tuple[str, list[Any]]:
    """Build shared WHERE SQL and bind parameters for catch listing and counting."""
    clauses: list[str] = []
    params: list[Any] = []

    if session_id is not None:
        clauses.append("session_id = ?")
        params.append(session_id)
    _append_ci_text_filter(clauses, params, "lake_name", _merge_filter_values(lake_name, lake_names))
    _append_ci_text_filter(clauses, params, "swim_name", _merge_filter_values(swim_name, swim_names))
    _append_ci_text_filter(clauses, params, "carp_type", _merge_filter_values(carp_type, carp_types))
    _append_ci_text_filter(clauses, params, "rod", _merge_filter_values(rod, rods))
    _append_ci_text_filter(
        clauses, params, "moon_phase", _merge_filter_values(moon_phase, moon_phases)
    )
    if min_grams is not None:
        op = ">=" if inclusive_weight else ">"
        clauses.append(f"weight_grams {op} ?")
        params.append(int(min_grams))
    if max_grams is not None:
        op = "<=" if inclusive_weight else "<"
        clauses.append(f"weight_grams {op} ?")
        params.append(int(max_grams))
    _append_ci_text_filter(clauses, params, "bait", _merge_filter_values(bait, baits))
    _append_ci_text_filter(clauses, params, "rig", _merge_filter_values(rig, rigs))
    _append_ci_text_filter(
        clauses, params, "pressure_trend", _merge_filter_values(pressure_trend, pressure_trends)
    )
    _append_ci_text_filter(
        clauses, params, "wind_direction", _merge_filter_values(wind_direction, wind_directions)
    )
    if clean_from := _normalize_optional_text(date_from):
        if len(clean_from) == 10:
            clauses.append("substr(caught_at, 1, 10) >= ?")
        else:
            clauses.append("caught_at >= ?")
        params.append(clean_from)
    if clean_to := _normalize_optional_text(date_to):
        if len(clean_to) == 10:
            clauses.append("substr(caught_at, 1, 10) <= ?")
        else:
            clauses.append("caught_at <= ?")
        params.append(clean_to)
    if has_photo is True:
        clauses.append("photo_key IS NOT NULL AND TRIM(photo_key) != ''")
    elif has_photo is False:
        clauses.append("(photo_key IS NULL OR TRIM(photo_key) = '')")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def query_catches(
    session_id: int | None = None,
    lake_name: str | None = None,
    swim_name: str | None = None,
    carp_type: str | None = None,
    rod: str | None = None,
    moon_phase: str | None = None,
    min_grams: int | None = None,
    max_grams: int | None = None,
    db_path: Path | str | None = None,
    *,
    bait: str | None = None,
    rig: str | None = None,
    pressure_trend: str | None = None,
    wind_direction: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    inclusive_weight: bool = False,
    has_photo: bool | None = None,
    lake_names: Sequence[str] | None = None,
    swim_names: Sequence[str] | None = None,
    carp_types: Sequence[str] | None = None,
    rods: Sequence[str] | None = None,
    baits: Sequence[str] | None = None,
    rigs: Sequence[str] | None = None,
    moon_phases: Sequence[str] | None = None,
    pressure_trends: Sequence[str] | None = None,
    wind_directions: Sequence[str] | None = None,
    season: str | None = None,
    seasons: Sequence[str] | None = None,
    sort_by: CatchSortBy = "caught_at_desc",
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query catches with optional compound/multi-value filters, season filter, sorting, and pagination."""
    order_clause = _CATCH_SORT_CLAUSES.get(sort_by)
    if order_clause is None:
        raise ValueError(
            f"Invalid sort_by {sort_by!r}. Expected one of: {', '.join(_CATCH_SORT_CLAUSES)}."
        )
    limit_int, offset_int = _validate_pagination(limit, offset)
    target_seasons = _resolve_season_filter(season, seasons)
    where_sql, params = _build_catch_filter_clauses(
        session_id=session_id,
        lake_name=lake_name,
        swim_name=swim_name,
        carp_type=carp_type,
        rod=rod,
        moon_phase=moon_phase,
        min_grams=min_grams,
        max_grams=max_grams,
        bait=bait,
        rig=rig,
        pressure_trend=pressure_trend,
        wind_direction=wind_direction,
        date_from=date_from,
        date_to=date_to,
        inclusive_weight=inclusive_weight,
        has_photo=has_photo,
        lake_names=lake_names,
        swim_names=swim_names,
        carp_types=carp_types,
        rods=rods,
        baits=baits,
        rigs=rigs,
        moon_phases=moon_phases,
        pressure_trends=pressure_trends,
        wind_directions=wind_directions,
    )

    if target_seasons is not None:
        sql = f"SELECT * FROM catches {where_sql} ORDER BY {order_clause}"
        with closing(get_connection(db_path)) as conn:
            rows = conn.execute(sql, params).fetchall()
        filtered = [
            dict(r)
            for r in rows
            if uk_meteorological_season(r["caught_at"]) in target_seasons
        ]
        if limit_int is None:
            return filtered[offset_int:]
        return filtered[offset_int : offset_int + limit_int]

    pagination_sql, pagination_params = _build_pagination_clause(limit_int, offset_int)
    sql = f"SELECT * FROM catches {where_sql} ORDER BY {order_clause} {pagination_sql}"

    with closing(get_connection(db_path)) as conn:
        rows = conn.execute(sql, [*params, *pagination_params]).fetchall()
        return [dict(r) for r in rows]


def count_catches(
    session_id: int | None = None,
    lake_name: str | None = None,
    swim_name: str | None = None,
    carp_type: str | None = None,
    rod: str | None = None,
    moon_phase: str | None = None,
    min_grams: int | None = None,
    max_grams: int | None = None,
    db_path: Path | str | None = None,
    *,
    bait: str | None = None,
    rig: str | None = None,
    pressure_trend: str | None = None,
    wind_direction: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    inclusive_weight: bool = False,
    has_photo: bool | None = None,
    lake_names: Sequence[str] | None = None,
    swim_names: Sequence[str] | None = None,
    carp_types: Sequence[str] | None = None,
    rods: Sequence[str] | None = None,
    baits: Sequence[str] | None = None,
    rigs: Sequence[str] | None = None,
    moon_phases: Sequence[str] | None = None,
    pressure_trends: Sequence[str] | None = None,
    wind_directions: Sequence[str] | None = None,
    season: str | None = None,
    seasons: Sequence[str] | None = None,
) -> int:
    """Count catches matching the exact same filter contract as query_catches()."""
    target_seasons = _resolve_season_filter(season, seasons)
    where_sql, params = _build_catch_filter_clauses(
        session_id=session_id,
        lake_name=lake_name,
        swim_name=swim_name,
        carp_type=carp_type,
        rod=rod,
        moon_phase=moon_phase,
        min_grams=min_grams,
        max_grams=max_grams,
        bait=bait,
        rig=rig,
        pressure_trend=pressure_trend,
        wind_direction=wind_direction,
        date_from=date_from,
        date_to=date_to,
        inclusive_weight=inclusive_weight,
        has_photo=has_photo,
        lake_names=lake_names,
        swim_names=swim_names,
        carp_types=carp_types,
        rods=rods,
        baits=baits,
        rigs=rigs,
        moon_phases=moon_phases,
        pressure_trends=pressure_trends,
        wind_directions=wind_directions,
    )
    if target_seasons is not None:
        sql = f"SELECT caught_at FROM catches {where_sql}"
        with closing(get_connection(db_path)) as conn:
            rows = conn.execute(sql, params).fetchall()
        return sum(1 for r in rows if uk_meteorological_season(r["caught_at"]) in target_seasons)

    sql = f"SELECT COUNT(*) AS cnt FROM catches {where_sql}"
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(sql, params).fetchone()
        return int(row["cnt"]) if row else 0


def summarize_catches(catches: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute counts, Mirror/Common split, PB, average weight, and rod breakdown for a catch list."""
    total = len(catches)
    mirrors = sum(1 for c in catches if c["carp_type"] == "Mirror")
    commons = sum(1 for c in catches if c["carp_type"] == "Common")
    weights = [c["weight_grams"] for c in catches]

    rod_breakdown = {}
    for rod_name in ("Left", "Middle", "Right"):
        rod_catches = [c for c in catches if c["rod"] == rod_name]
        rod_breakdown[rod_name] = {
            "total": len(rod_catches),
            "mirrors": sum(1 for c in rod_catches if c["carp_type"] == "Mirror"),
            "commons": sum(1 for c in rod_catches if c["carp_type"] == "Common"),
            "max_grams": max((c["weight_grams"] for c in rod_catches), default=0),
        }

    return {
        "total": total,
        "mirrors": mirrors,
        "commons": commons,
        "max_grams": max(weights, default=0),
        "avg_grams": int(round(sum(weights) / total)) if total else 0,
        "rods": rod_breakdown,
    }