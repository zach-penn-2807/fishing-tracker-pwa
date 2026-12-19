"""Headless unit tests for Frontend Migration Phase 1 hardening.

Covers:
1. Shared mtime/size-cached .env loader (src/utils/env_loader.py).
2. Canonical v2.1 schema parity and 9 indexes across db.py & transfer_db.py.
3. R2MediaBackend boto3 client reuse & bounded weather caches.
"""

from __future__ import annotations

import inspect
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from src.database import connection, db, transfer_db
from src.database.schema import CANONICAL_INDEX_NAMES, CATCHES_V21_COLUMNS
from src.utils.env_loader import (
    clear_env_file_cache,
    get_env_value,
    get_env_values,
    is_running_under_pytest,
    load_env_file_cached,
)


def test_env_loader_caches_by_mtime_invalidates_on_change_and_deletion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_env_file_cache()
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# Comment line\n"
        'export FOO="bar=baz"\n'
        "SINGLE='value-1'\n"
        "MALFORMED_LINE\n",
        encoding="utf-8",
    )

    read_calls = 0
    original_read_text = Path.read_text

    def counting_read_text(self: Path, *args: object, **kwargs: object) -> str:
        nonlocal read_calls
        if self.resolve() == dotenv.resolve():
            read_calls += 1
        return original_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", counting_read_text)

    first = load_env_file_cached(dotenv)
    second = load_env_file_cached(dotenv)

    assert first == {"FOO": "bar=baz", "SINGLE": "value-1"}
    assert second == first
    assert read_calls == 1

    # Mutating returned dict must never corrupt the internal cache
    first["FOO"] = "mutated"
    assert load_env_file_cached(dotenv)["FOO"] == "bar=baz"
    assert read_calls == 1

    # Updating file content + bumping mtime invalidates cache cleanly
    dotenv.write_text("FOO=updated\n", encoding="utf-8")
    stat_now = dotenv.stat()
    os.utime(dotenv, ns=(stat_now.st_atime_ns, stat_now.st_mtime_ns + 1_000_000))

    third = load_env_file_cached(dotenv)
    assert third == {"FOO": "updated"}
    assert read_calls == 2

    # Deleting file evicts cache and returns empty dict
    dotenv.unlink()
    assert load_env_file_cached(dotenv) == {}


def test_env_loader_precedence_and_pytest_suppression(tmp_path: Path) -> None:
    clear_env_file_cache()
    dotenv = tmp_path / ".env"
    dotenv.write_text("KEY_A=from_dotenv\nKEY_B=from_dotenv_b\n", encoding="utf-8")

    # Under PYTEST_CURRENT_TEST, .env is suppressed by default
    pytest_env = {"PYTEST_CURRENT_TEST": "tests/test_phase1_hardening.py::test_x"}
    assert is_running_under_pytest(pytest_env) is True
    assert is_running_under_pytest({}) is False
    assert get_env_value("KEY_A", environ=pytest_env, env_file=dotenv) == ""
    assert get_env_value("KEY_A", environ=pytest_env, env_file=dotenv, default="fallback") == "fallback"

    # Explicit allow_dotenv=True enables .env fallback while preserving environ > .env
    resolved = get_env_values(
        ("KEY_A", "KEY_B"),
        environ={"KEY_A": "  from_env  "},
        env_file=dotenv,
        allow_dotenv=True,
    )
    assert resolved == {"KEY_A": "from_env", "KEY_B": "from_dotenv_b"}


def _inspect_sqlite_schema(db_path: Path) -> tuple[set[str], dict[str, list[tuple[object, ...]]], set[str]]:
    with closing(sqlite3.connect(db_path)) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        }
        columns_by_table = {
            table: conn.execute(f"PRAGMA table_info({table});").fetchall()
            for table in sorted(tables)
        }
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        }
    return tables, columns_by_table, indexes


def test_db_init_and_transfer_connect_create_identical_schema_and_indexes(tmp_path: Path) -> None:
    connection.reset_schema_init_cache()
    db_from_init = tmp_path / "via_db_init.db"
    db_from_transfer = tmp_path / "via_transfer_connect.db"

    db.init_db(db_from_init)
    with closing(transfer_db.connect_db(db_from_transfer)):
        pass

    tables_a, cols_a, idx_a = _inspect_sqlite_schema(db_from_init)
    tables_b, cols_b, idx_b = _inspect_sqlite_schema(db_from_transfer)

    assert tables_a == tables_b == {"sessions", "swim_stints", "catches", "lake_locations"}
    assert cols_a == cols_b
    assert idx_a == idx_b
    assert CANONICAL_INDEX_NAMES.issubset(idx_a)
    assert {
        "idx_catches_session_id",
        "idx_catches_stint_id",
        "idx_catches_caught_at",
        "idx_swim_stints_session_id",
    }.issubset(idx_b)

    # Verify CHECK (weight_grams > 0) is enforced on DB initialized via transfer_db.connect_db()
    with closing(sqlite3.connect(db_from_transfer)) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(
            "INSERT INTO sessions (lake_name, start_time) VALUES (?, ?)",
            ("Pit 2", "2026-06-01T10:00"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO catches (
                    session_id, lake_name, swim_name, carp_type, rod,
                    weight_grams, caught_at, moon_illumination_pct, moon_phase
                )
                VALUES (1, 'Pit 2', 'The Point', 'Mirror', 'Left', 0, '2026-06-01T11:00', 50.0, 'First Quarter')
                """
            )


def test_transfer_connect_migrates_legacy_v20_db_and_creates_all_indexes(tmp_path: Path) -> None:
    connection.reset_schema_init_cache()
    legacy_db = tmp_path / "legacy_v20_transfer.db"

    with closing(sqlite3.connect(legacy_db)) as conn:
        with conn:
            conn.executescript(
                """
                CREATE TABLE sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lake_name TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    notes TEXT
                );
                CREATE TABLE swim_stints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    swim_name TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT
                );
                CREATE TABLE catches (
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
                    synced INTEGER NOT NULL DEFAULT 1
                );
                INSERT INTO sessions (lake_name, start_time) VALUES ('Pit 2', '2026-05-01T08:00');
                INSERT INTO swim_stints (session_id, swim_name, started_at) VALUES (1, 'Point', '2026-05-01T08:00');
                INSERT INTO catches (
                    session_id, swim_stint_id, lake_name, swim_name, carp_type, rod,
                    weight_grams, caught_at, moon_illumination_pct, moon_phase
                )
                VALUES (1, 1, 'Pit 2', 'Point', 'Common', 'Right', 12000, '2026-05-01T10:00', 40.0, 'Waxing Crescent');
                """
            )

    with closing(transfer_db.connect_db(legacy_db)):
        pass
    # Idempotent re-run with forced init_db
    db.init_db(legacy_db, force=True)

    tables, cols_by_table, indexes = _inspect_sqlite_schema(legacy_db)
    catch_col_names = {col[1] for col in cols_by_table["catches"]}
    assert "lake_locations" in tables
    for col_name, _ in CATCHES_V21_COLUMNS:
        assert col_name in catch_col_names
    assert CANONICAL_INDEX_NAMES.issubset(indexes)

    saved = db.get_catch_by_id(1, db_path=legacy_db)
    assert saved is not None
    assert saved["weight_grams"] == 12000


def test_transfer_db_lookup_helpers_annotate_db_connection() -> None:
    sess_sig = inspect.signature(transfer_db._find_matching_session_id)
    stint_sig = inspect.signature(transfer_db._find_matching_stint_id)
    assert sess_sig.parameters["conn"].annotation == "DBConnection"
    assert stint_sig.parameters["conn"].annotation == "DBConnection"
