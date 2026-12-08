"""Environment path resolution and safety guards for Live vs. Test databases."""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

LIVE_DB_PATH = Path("data/fishing.db")
TEST_DB_PATH = Path("data/fishing_test.db")

_CANONICAL_TABLES = ("sessions", "swim_stints", "catches", "lake_locations")


def resolve_db_path(is_test_mode: bool) -> Path:
    """Return the canonical database path for the requested mode.

    Live mode is the default whenever ``is_test_mode`` is False.
    """
    return TEST_DB_PATH if is_test_mode else LIVE_DB_PATH


def get_environment_label(is_test_mode: bool) -> str:
    """Return a clear, user-facing environment label."""
    return "Test" if is_test_mode else "Live"


def assert_not_live_db(
    db_path: Path | str,
    live_db_path: Path | str = LIVE_DB_PATH,
) -> None:
    """Raise ValueError if ``db_path`` points to the live database.

    All destructive test-only helpers (clear test DB, seed test DB) must call
    this guard before modifying any rows.
    """
    target = Path(db_path).resolve()
    live = Path(live_db_path).resolve()
    if target == live:
        raise ValueError(
            "Safety guard triggered: destructive test operations cannot run "
            "against the live database."
        )


def is_database_empty(
    db_path: Path | str,
    live_db_path: Path | str = LIVE_DB_PATH,
) -> bool:
    """Return True only if the target database does not exist or all tables have 0 rows."""
    from src.database.connection import open_connection, should_use_turso

    using_turso = should_use_turso(db_path, live_db_path=live_db_path)
    if not using_turso:
        path = Path(db_path)
        if str(path) != ":memory:" and not path.exists():
            return True

    with closing(open_connection(db_path, live_db_path=live_db_path)) as conn:
        existing_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

        for table in _CANONICAL_TABLES:
            if table not in existing_tables:
                continue
            count_row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            if count_row is not None and int(count_row[0]) > 0:
                return False

    return True


def build_backup_filename(
    is_test_mode: bool,
    now: datetime | None = None,
) -> str:
    """Build a clearly labelled JSON backup filename for browser downloads."""
    timestamp_dt = now if now is not None else datetime.now(UTC)
    stamp = timestamp_dt.strftime("%Y%m%d_%H%M%S")
    prefix = "fishing_test_backup" if is_test_mode else "fishing_live_backup"
    return f"{prefix}_{stamp}.json"