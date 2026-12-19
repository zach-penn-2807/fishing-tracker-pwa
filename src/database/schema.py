"""Single canonical v2.1 SQLite/libSQL schema definition and idempotent migration runner."""

from __future__ import annotations

import sqlite3

from src.database.connection import LibSQLConnectionAdapter

DBConnection = sqlite3.Connection | LibSQLConnectionAdapter

CATCHES_V21_COLUMNS: tuple[tuple[str, str], ...] = (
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

TABLES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lake_name TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS swim_stints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    swim_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS catches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    swim_stint_id INTEGER,
    lake_name TEXT NOT NULL,
    swim_name TEXT NOT NULL,
    carp_type TEXT NOT NULL CHECK (carp_type IN ('Mirror', 'Common')),
    rod TEXT NOT NULL CHECK (rod IN ('Left', 'Middle', 'Right')),
    weight_grams INTEGER NOT NULL CHECK (weight_grams > 0),
    caught_at TEXT NOT NULL,
    moon_illumination_pct REAL NOT NULL,
    moon_phase TEXT NOT NULL,
    description TEXT,
    notes TEXT,
    synced INTEGER NOT NULL DEFAULT 1,
    bait TEXT,
    rig TEXT,
    air_pressure_hpa REAL,
    pressure_trend TEXT,
    wind_direction TEXT,
    wind_speed_mph REAL,
    temperature_c REAL,
    photo_key TEXT,
    moonrise_at TEXT,
    moonset_at TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (swim_stint_id) REFERENCES swim_stints(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS lake_locations (
    lake TEXT PRIMARY KEY,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL
);
"""

CANONICAL_INDEXES: tuple[tuple[str, str], ...] = (
    (
        "idx_catches_lake_swim",
        "CREATE INDEX IF NOT EXISTS idx_catches_lake_swim ON catches(lake_name, swim_name);",
    ),
    (
        "idx_catches_carp_rod",
        "CREATE INDEX IF NOT EXISTS idx_catches_carp_rod ON catches(carp_type, rod);",
    ),
    (
        "idx_catches_weight",
        "CREATE INDEX IF NOT EXISTS idx_catches_weight ON catches(weight_grams);",
    ),
    (
        "idx_catches_moon",
        "CREATE INDEX IF NOT EXISTS idx_catches_moon ON catches(moon_phase);",
    ),
    (
        "idx_catches_bait_rig",
        "CREATE INDEX IF NOT EXISTS idx_catches_bait_rig ON catches(bait, rig);",
    ),
    (
        "idx_catches_session_id",
        "CREATE INDEX IF NOT EXISTS idx_catches_session_id ON catches(session_id);",
    ),
    (
        "idx_catches_stint_id",
        "CREATE INDEX IF NOT EXISTS idx_catches_stint_id ON catches(swim_stint_id);",
    ),
    (
        "idx_catches_caught_at",
        "CREATE INDEX IF NOT EXISTS idx_catches_caught_at ON catches(caught_at DESC);",
    ),
    (
        "idx_swim_stints_session_id",
        "CREATE INDEX IF NOT EXISTS idx_swim_stints_session_id ON swim_stints(session_id);",
    ),
)

CANONICAL_INDEX_NAMES: frozenset[str] = frozenset(name for name, _ in CANONICAL_INDEXES)


def migrate_catches_v21_columns(conn: DBConnection) -> None:
    """Idempotently append any missing v2.1 nullable columns to the catches table."""
    existing_columns = {
        row["name"] if hasattr(row, "keys") else row[1]
        for row in conn.execute("PRAGMA table_info(catches);").fetchall()
    }
    for column_name, column_type in CATCHES_V21_COLUMNS:
        if column_name not in existing_columns:
            conn.execute(
                f"ALTER TABLE catches ADD COLUMN {column_name} {column_type};"
            )


def ensure_v21_schema(conn: DBConnection) -> None:
    """Create canonical v2.1 tables, migrate legacy v2.0 columns, and ensure all 9 indexes."""
    conn.executescript(TABLES_SCHEMA_SQL)
    migrate_catches_v21_columns(conn)
    for _, index_sql in CANONICAL_INDEXES:
        conn.execute(index_sql)
