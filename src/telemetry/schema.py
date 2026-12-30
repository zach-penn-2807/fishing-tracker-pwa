"""Idempotent SQLite/libSQL schema definition for the isolated Demo telemetry database."""

from __future__ import annotations

import sqlite3

from src.database.connection import LibSQLConnectionAdapter

TelemetryDBConnection = sqlite3.Connection | LibSQLConnectionAdapter

TELEMETRY_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS telemetry_visits (
    session_id TEXT PRIMARY KEY,
    visitor_hash TEXT NOT NULL,
    started_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    active_seconds INTEGER NOT NULL DEFAULT 0 CHECK (active_seconds >= 0),
    device_type TEXT NOT NULL DEFAULT 'unknown',
    referrer_domain TEXT NOT NULL DEFAULT 'direct',
    landing_path TEXT NOT NULL DEFAULT '/',
    nlq_live_count INTEGER NOT NULL DEFAULT 0,
    nlq_cached_count INTEGER NOT NULL DEFAULT 0,
    nlq_preset_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS telemetry_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    target TEXT NOT NULL,
    meta_json TEXT,
    FOREIGN KEY (session_id) REFERENCES telemetry_visits(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS telemetry_nlq_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    question TEXT NOT NULL,
    outcome TEXT NOT NULL,
    from_cache INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (session_id) REFERENCES telemetry_visits(session_id) ON DELETE CASCADE
);
"""

TELEMETRY_INDEXES: tuple[tuple[str, str], ...] = (
    (
        "idx_telemetry_visits_started_at",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_visits_started_at "
        "ON telemetry_visits(started_at DESC);",
    ),
    (
        "idx_telemetry_visits_last_seen_at",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_visits_last_seen_at "
        "ON telemetry_visits(last_seen_at DESC);",
    ),
    (
        "idx_telemetry_visits_visitor_hash",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_visits_visitor_hash "
        "ON telemetry_visits(visitor_hash);",
    ),
    (
        "idx_telemetry_events_session_id",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_events_session_id "
        "ON telemetry_events(session_id);",
    ),
    (
        "idx_telemetry_events_occurred_at",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_events_occurred_at "
        "ON telemetry_events(occurred_at DESC);",
    ),
    (
        "idx_telemetry_events_type_target",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_events_type_target "
        "ON telemetry_events(event_type, target);",
    ),
    (
        "idx_telemetry_nlq_occurred_at",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_nlq_occurred_at "
        "ON telemetry_nlq_logs(occurred_at DESC);",
    ),
    (
        "idx_telemetry_nlq_session_id",
        "CREATE INDEX IF NOT EXISTS idx_telemetry_nlq_session_id "
        "ON telemetry_nlq_logs(session_id);",
    ),
)

TELEMETRY_INDEX_NAMES: frozenset[str] = frozenset(name for name, _ in TELEMETRY_INDEXES)


def ensure_telemetry_schema(conn: TelemetryDBConnection) -> None:
    """Create telemetry tables and indexes idempotently."""
    conn.executescript(TELEMETRY_TABLES_SQL)
    for _, index_sql in TELEMETRY_INDEXES:
        conn.execute(index_sql)
    conn.commit()
