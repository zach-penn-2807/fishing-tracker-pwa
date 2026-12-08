from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.connection import (
    LibSQLConnectionAdapter,
    is_schema_initialized,
    mark_schema_initialized,
    open_connection,
)
from src.database.env import LIVE_DB_PATH
from src.utils.transfer import (
    CURRENT_FORMAT_VERSION,
    PreparedBundle,
    make_catch_match_key,
    prepare_import_bundle,
)

DEFAULT_DB_PATH = LIVE_DB_PATH
DBConnection = sqlite3.Connection | LibSQLConnectionAdapter

_CATCHES_V21_COLUMNS: tuple[tuple[str, str], ...] = (
    ("bait", "TEXT"),
    ("rig", "TEXT"),
    ("air_pressure_hpa", "REAL"),
    ("pressure_trend", "TEXT"),
    ("wind_direction", "TEXT"),
    ("wind_speed_mph", "REAL"),
    ("temperature_c", "REAL"),
    ("photo_key", "TEXT"),
    ("moonrise_at", "TEXT"),
    ("moonset_at", "TEXT"),
)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lake_name TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT,
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS swim_stints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    swim_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS catches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    swim_stint_id INTEGER REFERENCES swim_stints(id) ON DELETE SET NULL,
    lake_name TEXT NOT NULL,
    swim_name TEXT NOT NULL,
    carp_type TEXT NOT NULL CHECK (carp_type IN ('Mirror', 'Common')),
    rod TEXT NOT NULL CHECK (rod IN ('Left', 'Middle', 'Right')),
    weight_grams INTEGER NOT NULL,
    caught_at TEXT NOT NULL,
    moon_illumination_pct REAL NOT NULL,
    moon_phase TEXT NOT NULL,
    description TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    synced INTEGER DEFAULT 1,
    bait TEXT,
    rig TEXT,
    air_pressure_hpa REAL,
    pressure_trend TEXT,
    wind_direction TEXT,
    wind_speed_mph REAL,
    temperature_c REAL,
    photo_key TEXT,
    moonrise_at TEXT,
    moonset_at TEXT
);

CREATE TABLE IF NOT EXISTS lake_locations (
    lake TEXT PRIMARY KEY,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL
);
"""


@dataclass
class FlaggedCatchMatch:
    catch_ref: str
    temp_session_id: str
    temp_stint_id: str
    match_key: tuple[str, int, str, str]
    reason: str  # "existing_db" | "duplicate_in_bundle"
    catch: dict[str, Any]


@dataclass
class ImportPreview:
    prepared: PreparedBundle
    flagged_matches: list[FlaggedCatchMatch] = field(default_factory=list)


@dataclass
class ImportReport:
    mode: str
    sessions_inserted: int = 0
    sessions_reused: int = 0
    stints_inserted: int = 0
    stints_reused: int = 0
    catches_inserted: int = 0
    catches_skipped: int = 0
    deflagged_imported: int = 0
    moon_backfilled_count: int = 0
    lake_locations_upserted: int = 0


def _ensure_v21_columns(conn: DBConnection) -> None:
    """Idempotently append any missing v2.1 columns when opening a legacy v2.0 DB."""
    existing_columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(catches);").fetchall()
    }
    for column_name, column_type in _CATCHES_V21_COLUMNS:
        if column_name not in existing_columns:
            conn.execute(
                f"ALTER TABLE catches ADD COLUMN {column_name} {column_type};"
            )


def connect_db(db_path: str | Path = DEFAULT_DB_PATH) -> DBConnection:
    """Open a transfer DB connection routed to Turso (Live + configured) or local SQLite."""
    conn = open_connection(db_path, live_db_path=LIVE_DB_PATH)
    if not is_schema_initialized(db_path, live_db_path=LIVE_DB_PATH):
        with conn:
            conn.executescript(SCHEMA_SQL)
            _ensure_v21_columns(conn)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_catches_bait_rig ON catches(bait, rig);"
            )
        mark_schema_initialized(db_path, live_db_path=LIVE_DB_PATH)
    return conn


def _fetch_existing_catch_keys(conn: DBConnection) -> set[tuple[str, int, str, str]]:
    rows = conn.execute(
        "SELECT caught_at, weight_grams, carp_type, rod FROM catches"
    ).fetchall()
    keys: set[tuple[str, int, str, str]] = set()
    for r in rows:
        keys.add(
            (
                str(r["caught_at"]).strip(),
                int(r["weight_grams"]),
                str(r["carp_type"]).strip(),
                str(r["rod"]).strip(),
            )
        )
    return keys


def preview_import_bundle(
    payload: Any,
    mode: str = "append",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> ImportPreview:
    """Validate bundle and flag matching catches (caught_at, weight_grams, carp_type, rod)."""
    prepared = prepare_import_bundle(payload)
    flagged: list[FlaggedCatchMatch] = []

    if prepared.errors:
        return ImportPreview(prepared=prepared, flagged_matches=[])
    if mode == "append":
        with closing(connect_db(db_path)) as conn:
            existing_keys = _fetch_existing_catch_keys(conn)
    else:
        existing_keys = set()
    seen_bundle_keys: set[tuple[str, int, str, str]] = set()

    for sess in prepared.sessions:
        temp_sid = str(sess.get("temp_session_id", ""))
        for catch in sess.get("catches", []):
            key = make_catch_match_key(catch)
            reason: str | None = None
            if mode == "append" and key in existing_keys:
                reason = "existing_db"
            elif key in seen_bundle_keys:
                reason = "duplicate_in_bundle"

            if reason is not None:
                flagged.append(
                    FlaggedCatchMatch(
                        catch_ref=str(catch.get("catch_ref", "")),
                        temp_session_id=temp_sid,
                        temp_stint_id=str(catch.get("temp_stint_id", "")),
                        match_key=key,
                        reason=reason,
                        catch=catch,
                    )
                )
            else:
                seen_bundle_keys.add(key)

    return ImportPreview(prepared=prepared, flagged_matches=flagged)


def _find_matching_session_id(
    conn: sqlite3.Connection,
    lake_name: str,
    start_time: str,
    end_time: str | None,
) -> int | None:
    if end_time is None:
        row = conn.execute(
            """
            SELECT id FROM sessions
            WHERE lake_name = ? AND start_time = ? AND end_time IS NULL
            ORDER BY id ASC LIMIT 1
            """,
            (lake_name, start_time),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT id FROM sessions
            WHERE lake_name = ? AND start_time = ? AND end_time = ?
            ORDER BY id ASC LIMIT 1
            """,
            (lake_name, start_time, end_time),
        ).fetchone()
    return int(row["id"]) if row else None


def _find_matching_stint_id(
    conn: sqlite3.Connection,
    session_id: int,
    swim_name: str,
    started_at: str,
    ended_at: str | None,
) -> int | None:
    if ended_at is None:
        row = conn.execute(
            """
            SELECT id FROM swim_stints
            WHERE session_id = ? AND swim_name = ? AND started_at = ? AND ended_at IS NULL
            ORDER BY id ASC LIMIT 1
            """,
            (session_id, swim_name, started_at),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT id FROM swim_stints
            WHERE session_id = ? AND swim_name = ? AND started_at = ? AND ended_at = ?
            ORDER BY id ASC LIMIT 1
            """,
            (session_id, swim_name, started_at, ended_at),
        ).fetchone()
    return int(row["id"]) if row else None


def import_v2_bundle(
    payload: Any,
    mode: str = "append",
    deflagged_catch_refs: set[str] | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> ImportReport:
    """Import a v2.0 or v2.1 JSON bundle into SQLite in 'replace' or 'append' mode.

    In 'append' mode, catches matching (caught_at, weight_grams, carp_type, rod)
    are skipped unless their `catch_ref` is included in `deflagged_catch_refs`.
    """
    if mode not in {"replace", "append"}:
        raise ValueError(f"Unsupported import mode '{mode}'. Expected 'replace' or 'append'.")

    deflagged_refs = deflagged_catch_refs or set()
    prepared = prepare_import_bundle(payload)
    if prepared.errors:
        raise ValueError("Bundle validation failed: " + "; ".join(prepared.errors))

    conn = connect_db(db_path)
    report = ImportReport(mode=mode, moon_backfilled_count=prepared.moon_backfilled_count)

    try:
        conn.execute("BEGIN;")

        if mode == "replace":
            conn.execute("DELETE FROM catches;")
            conn.execute("DELETE FROM swim_stints;")
            conn.execute("DELETE FROM sessions;")
            conn.execute("DELETE FROM lake_locations;")

        for loc in prepared.lake_locations:
            conn.execute(
                """
                INSERT INTO lake_locations (lake, latitude, longitude)
                VALUES (?, ?, ?)
                ON CONFLICT(lake) DO UPDATE SET
                    latitude = excluded.latitude,
                    longitude = excluded.longitude
                """,
                (
                    str(loc["lake"]).strip(),
                    float(loc["latitude"]),
                    float(loc["longitude"]),
                ),
            )
            report.lake_locations_upserted += 1

        existing_keys = _fetch_existing_catch_keys(conn) if mode == "append" else set()
        seen_keys: set[tuple[str, int, str, str]] = set(existing_keys)

        for sess in prepared.sessions:
            lake_name = str(sess["lake_name"]).strip()
            start_time = str(sess["start_time"]).strip()
            end_time = sess["end_time"]
            notes = str(sess.get("notes") or "")

            session_id: int | None = None
            if mode == "append":
                session_id = _find_matching_session_id(conn, lake_name, start_time, end_time)

            if session_id is not None:
                report.sessions_reused += 1
            else:
                cur = conn.execute(
                    """
                    INSERT INTO sessions (lake_name, start_time, end_time, notes)
                    VALUES (?, ?, ?, ?)
                    """,
                    (lake_name, start_time, end_time, notes),
                )
                session_id = int(cur.lastrowid)
                report.sessions_inserted += 1

            stint_id_map: dict[str, int] = {}
            default_stint_id: int | None = None

            for stint in sess.get("swim_stints", []):
                temp_stint_id = str(stint["temp_stint_id"])
                swim_name = str(stint["swim_name"]).strip()
                started_at = str(stint["started_at"]).strip()
                ended_at = stint["ended_at"]

                existing_stint_id: int | None = None
                if mode == "append":
                    existing_stint_id = _find_matching_stint_id(
                        conn, session_id, swim_name, started_at, ended_at
                    )

                if existing_stint_id is not None:
                    stint_db_id = existing_stint_id
                    report.stints_reused += 1
                else:
                    cur_stint = conn.execute(
                        """
                        INSERT INTO swim_stints (session_id, swim_name, started_at, ended_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (session_id, swim_name, started_at, ended_at),
                    )
                    stint_db_id = int(cur_stint.lastrowid)
                    report.stints_inserted += 1

                stint_id_map[temp_stint_id] = stint_db_id
                if default_stint_id is None:
                    default_stint_id = stint_db_id

            for catch in sess.get("catches", []):
                catch_ref = str(catch.get("catch_ref", ""))
                key = make_catch_match_key(catch)
                is_deflagged = catch_ref in deflagged_refs

                if mode == "append" and key in seen_keys and not is_deflagged:
                    report.catches_skipped += 1
                    continue

                linked_temp_stint = str(catch.get("temp_stint_id", ""))
                resolved_stint_id = stint_id_map.get(linked_temp_stint, default_stint_id)

                conn.execute(
                    """
                    INSERT INTO catches (
                        session_id, swim_stint_id, lake_name, swim_name,
                        carp_type, rod, weight_grams, caught_at,
                        moon_illumination_pct, moon_phase, description, notes, synced,
                        bait, rig, air_pressure_hpa, pressure_trend,
                        wind_direction, wind_speed_mph, temperature_c,
                        photo_key, moonrise_at, moonset_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        resolved_stint_id,
                        str(catch["lake_name"]).strip(),
                        str(catch["swim_name"]).strip(),
                        str(catch["carp_type"]).strip(),
                        str(catch["rod"]).strip(),
                        int(catch["weight_grams"]),
                        str(catch["caught_at"]).strip(),
                        float(catch["moon_illumination_pct"]),
                        str(catch["moon_phase"]).strip(),
                        str(catch.get("description") or ""),
                        str(catch.get("notes") or ""),
                        catch.get("bait"),
                        catch.get("rig"),
                        catch.get("air_pressure_hpa"),
                        catch.get("pressure_trend"),
                        catch.get("wind_direction"),
                        catch.get("wind_speed_mph"),
                        catch.get("temperature_c"),
                        catch.get("photo_key"),
                        catch.get("moonrise_at"),
                        catch.get("moonset_at"),
                    ),
                )
                report.catches_inserted += 1
                if is_deflagged and key in seen_keys:
                    report.deflagged_imported += 1
                seen_keys.add(key)

        conn.commit()
        return report
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def export_v2_bundle(
    lake_name: str | None = None,
    from_dt: str | datetime | None = None,
    to_dt: str | datetime | None = None,
    session_ids: list[int] | None = None,
    source: str = "fishing_tracker_pwa_v2",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Export filtered sessions, swim_stints, catches, and lake_locations into a v2.1 JSON bundle."""
    conn = connect_db(db_path)
    try:
        from_iso = (
            from_dt.isoformat()
            if isinstance(from_dt, datetime)
            else (str(from_dt).strip() if from_dt else None)
        )
        to_iso = (
            to_dt.isoformat()
            if isinstance(to_dt, datetime)
            else (str(to_dt).strip() if to_dt else None)
        )

        clauses: list[str] = []
        params: list[Any] = []
        clean_lake_filter = lake_name.strip() if lake_name and lake_name.strip() != "All" else None

        if clean_lake_filter:
            clauses.append("lake_name = ?")
            params.append(clean_lake_filter)

        if from_iso:
            clauses.append("start_time >= ?")
            params.append(from_iso)

        if to_iso:
            clauses.append("start_time <= ?")
            params.append(to_iso)

        if session_ids:
            placeholders = ",".join("?" for _ in session_ids)
            clauses.append(f"id IN ({placeholders})")
            params.extend(int(sid) for sid in session_ids)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sess_rows = conn.execute(
            f"SELECT id, lake_name, start_time, end_time, notes FROM sessions {where_sql} ORDER BY start_time ASC, id ASC",
            params,
        ).fetchall()

        exported_sessions: list[dict[str, Any]] = []
        exported_lakes: set[str] = set()
        for idx, s_row in enumerate(sess_rows, start=1):
            db_sid = int(s_row["id"])
            temp_sid = f"sess_{idx:03d}"
            exported_lakes.add(str(s_row["lake_name"]))

            stint_rows = conn.execute(
                """
                SELECT id, session_id, swim_name, started_at, ended_at
                FROM swim_stints
                WHERE session_id = ?
                ORDER BY started_at ASC, id ASC
                """,
                (db_sid,),
            ).fetchall()

            stint_db_to_temp: dict[int, str] = {}
            exported_stints: list[dict[str, Any]] = []
            for s_idx, t_row in enumerate(stint_rows, start=1):
                db_tid = int(t_row["id"])
                temp_tid = f"{temp_sid}_stint_{s_idx:02d}"
                stint_db_to_temp[db_tid] = temp_tid
                exported_stints.append(
                    {
                        "temp_stint_id": temp_tid,
                        "swim_name": t_row["swim_name"],
                        "started_at": t_row["started_at"],
                        "ended_at": t_row["ended_at"],
                    }
                )

            catch_rows = conn.execute(
                """
                SELECT
                    id, session_id, swim_stint_id, lake_name, swim_name,
                    carp_type, rod, weight_grams, caught_at,
                    moon_illumination_pct, moon_phase, description, notes,
                    bait, rig, air_pressure_hpa, pressure_trend,
                    wind_direction, wind_speed_mph, temperature_c,
                    photo_key, moonrise_at, moonset_at
                FROM catches
                WHERE session_id = ?
                ORDER BY caught_at ASC, id ASC
                """,
                (db_sid,),
            ).fetchall()

            exported_catches: list[dict[str, Any]] = []
            for c_row in catch_rows:
                raw_stint_id = c_row["swim_stint_id"]
                mapped_temp_tid = (
                    stint_db_to_temp.get(int(raw_stint_id), "")
                    if raw_stint_id is not None
                    else (exported_stints[0]["temp_stint_id"] if exported_stints else "")
                )
                exported_catches.append(
                    {
                        "temp_stint_id": mapped_temp_tid,
                        "lake_name": c_row["lake_name"],
                        "swim_name": c_row["swim_name"],
                        "carp_type": c_row["carp_type"],
                        "rod": c_row["rod"],
                        "weight_grams": int(c_row["weight_grams"]),
                        "caught_at": c_row["caught_at"],
                        "moon_illumination_pct": float(c_row["moon_illumination_pct"]),
                        "moon_phase": c_row["moon_phase"],
                        "description": c_row["description"] or "",
                        "notes": c_row["notes"] or "",
                        "bait": c_row["bait"],
                        "rig": c_row["rig"],
                        "air_pressure_hpa": c_row["air_pressure_hpa"],
                        "pressure_trend": c_row["pressure_trend"],
                        "wind_direction": c_row["wind_direction"],
                        "wind_speed_mph": c_row["wind_speed_mph"],
                        "temperature_c": c_row["temperature_c"],
                        "photo_key": c_row["photo_key"],
                        "moonrise_at": c_row["moonrise_at"],
                        "moonset_at": c_row["moonset_at"],
                    }
                )

            exported_sessions.append(
                {
                    "temp_session_id": temp_sid,
                    "lake_name": s_row["lake_name"],
                    "start_time": s_row["start_time"],
                    "end_time": s_row["end_time"],
                    "notes": s_row["notes"] or "",
                    "swim_stints": exported_stints,
                    "catches": exported_catches,
                }
            )

        is_filtered = bool(clauses)
        if not is_filtered:
            loc_rows = conn.execute(
                "SELECT lake, latitude, longitude FROM lake_locations ORDER BY lake ASC"
            ).fetchall()
        else:
            target_lakes = sorted(exported_lakes | ({clean_lake_filter} if clean_lake_filter else set()))
            if target_lakes:
                placeholders = ",".join("?" for _ in target_lakes)
                loc_rows = conn.execute(
                    f"SELECT lake, latitude, longitude FROM lake_locations WHERE lake IN ({placeholders}) ORDER BY lake ASC",
                    target_lakes,
                ).fetchall()
            else:
                loc_rows = []

        exported_lake_locations = [
            {
                "lake": r["lake"],
                "latitude": float(r["latitude"]),
                "longitude": float(r["longitude"]),
            }
            for r in loc_rows
        ]

        return {
            "format_version": CURRENT_FORMAT_VERSION,
            "exported_at": datetime.now(UTC).isoformat(),
            "source": source,
            "lake_locations": exported_lake_locations,
            "sessions": exported_sessions,
        }
    finally:
        conn.close()


def export_v2_bundle_json(
    lake_name: str | None = None,
    from_dt: str | datetime | None = None,
    to_dt: str | datetime | None = None,
    session_ids: list[int] | None = None,
    source: str = "fishing_tracker_pwa_v2",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> str:
    """Serialize a filtered v2.1 bundle to pretty-printed JSON text."""
    bundle = export_v2_bundle(
        lake_name=lake_name,
        from_dt=from_dt,
        to_dt=to_dt,
        session_ids=session_ids,
        source=source,
        db_path=db_path,
    )
    return json.dumps(bundle, indent=2)