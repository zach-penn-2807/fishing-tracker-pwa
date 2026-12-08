"""Headless unit tests for the unified connection factory and libSQL adapter."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from src.database.config import TURSO_TOKEN_ENV, TURSO_URL_ENV
from src.database.connection import (
    DictRow,
    LibSQLConnectionAdapter,
    describe_storage_target,
    is_live_db_target,
    is_schema_initialized,
    mark_schema_initialized,
    open_connection,
    reset_schema_init_cache,
    should_use_turso,
    split_sql_statements,
)
from src.database.env import LIVE_DB_PATH, TEST_DB_PATH


def _make_tuple_backed_sqlite_conn() -> sqlite3.Connection:
    """Create an in-memory sqlite3 connection returning plain tuples (mimicking raw libsql)."""
    return sqlite3.connect(":memory:")


def test_dict_row_supports_name_index_and_dict_conversion() -> None:
    row = DictRow(("id", "lake_name", "weight_grams"), (7, "Pit 2", 13608))

    assert row["id"] == 7
    assert row["lake_name"] == "Pit 2"
    assert row[2] == 13608
    assert len(row) == 3
    assert "weight_grams" in row
    assert dict(row) == {"id": 7, "lake_name": "Pit 2", "weight_grams": 13608}


def test_split_sql_statements_handles_comments_and_multiline_ddl() -> None:
    script = """
    -- Leading comment
    PRAGMA foreign_keys = ON;

    CREATE TABLE IF NOT EXISTS sample (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        note TEXT DEFAULT 'semi;colon'
    );

    CREATE INDEX IF NOT EXISTS idx_sample ON sample(id);
    """

    statements = split_sql_statements(script)

    assert len(statements) == 3
    assert statements[0] == "PRAGMA foreign_keys = ON;"
    assert "CREATE TABLE IF NOT EXISTS sample" in statements[1]
    assert "CREATE INDEX IF NOT EXISTS idx_sample" in statements[2]


def test_libsql_adapter_matches_sqlite3_row_and_transaction_semantics() -> None:
    raw = _make_tuple_backed_sqlite_conn()
    adapter = LibSQLConnectionAdapter(raw)

    with closing(adapter):
        adapter.executescript(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL
            );
            """
        )

        # Successful context block commits automatically
        with adapter:
            cur = adapter.execute("INSERT INTO items (name) VALUES (?)", ("Cell Boilie",))
            assert cur.lastrowid == 1
            assert cur.rowcount == 1

        # Failing context block rolls back automatically
        with pytest.raises(RuntimeError, match="boom"):
            with adapter:
                adapter.execute("INSERT INTO items (name) VALUES (?)", ("Should Rollback",))
                raise RuntimeError("boom")

        rows = adapter.execute("SELECT id, name FROM items ORDER BY id ASC").fetchall()
        assert len(rows) == 1
        assert rows[0]["name"] == "Cell Boilie"
        assert rows[0][1] == "Cell Boilie"
        assert dict(rows[0]) == {"id": 1, "name": "Cell Boilie"}


def test_routing_uses_turso_only_for_live_mode_when_configured(tmp_path: Path) -> None:
    env = {
        TURSO_URL_ENV: "libsql://dad-fishing-prod.turso.io",
        TURSO_TOKEN_ENV: "super-secret-token",
    }
    demo_path = tmp_path / "fishing_demo.db"

    assert is_live_db_target(None) is True
    assert is_live_db_target(LIVE_DB_PATH) is True
    assert is_live_db_target(TEST_DB_PATH) is False
    assert is_live_db_target(demo_path) is False
    assert is_live_db_target(":memory:") is False

    assert should_use_turso(LIVE_DB_PATH, environ=env, env_file=None) is True
    assert should_use_turso(None, environ=env, env_file=None) is True
    assert should_use_turso(TEST_DB_PATH, environ=env, env_file=None) is False
    assert should_use_turso(demo_path, environ=env, env_file=None) is False
    assert should_use_turso(LIVE_DB_PATH, environ={}, env_file=None) is False


def test_open_connection_routes_live_to_turso_and_test_to_sqlite(tmp_path: Path) -> None:
    env = {
        TURSO_URL_ENV: "libsql://dad-fishing-prod.turso.io",
        TURSO_TOKEN_ENV: "secret-token",
    }
    connector_calls: list[tuple[str, str]] = []

    def fake_connector(url: str, token: str) -> sqlite3.Connection:
        connector_calls.append((url, token))
        return _make_tuple_backed_sqlite_conn()

    # Live target -> uses fake Turso connector wrapped in LibSQLConnectionAdapter
    with closing(
        open_connection(
            LIVE_DB_PATH,
            environ=env,
            env_file=None,
            turso_connector=fake_connector,
        )
    ) as live_conn:
        assert isinstance(live_conn, LibSQLConnectionAdapter)
        fk_row = live_conn.execute("PRAGMA foreign_keys;").fetchone()
        assert fk_row is not None
        assert fk_row[0] == 1

    assert connector_calls == [("libsql://dad-fishing-prod.turso.io", "secret-token")]

    # Test target -> ignores Turso env vars and opens local SQLite file
    test_file = tmp_path / "fishing_test.db"
    with closing(
        open_connection(
            test_file,
            environ=env,
            env_file=None,
            turso_connector=fake_connector,
        )
    ) as test_conn:
        assert isinstance(test_conn, sqlite3.Connection)
        fk_row = test_conn.execute("PRAGMA foreign_keys;").fetchone()
        assert fk_row is not None
        assert fk_row[0] == 1

    assert len(connector_calls) == 1
    assert test_file.exists()


def test_describe_storage_target_never_leaks_auth_token() -> None:
    env = {
        TURSO_URL_ENV: "libsql://dad-fishing-prod.turso.io",
        TURSO_TOKEN_ENV: "very-secret-token-value",
    }

    live_desc = describe_storage_target(LIVE_DB_PATH, environ=env, env_file=None)
    assert live_desc.backend == "turso"
    assert live_desc.label == "Turso Cloud"
    assert live_desc.target == "dad-fishing-prod.turso.io"
    assert "very-secret-token-value" not in str(live_desc)

    test_desc = describe_storage_target(TEST_DB_PATH, environ=env, env_file=None)
    assert test_desc.backend == "sqlite"
    assert test_desc.label == "Local SQLite"
    assert test_desc.target == str(TEST_DB_PATH)


def test_lazy_schema_init_cache_tracks_targets_and_invalidates_deleted_sqlite(
    tmp_path: Path,
) -> None:
    reset_schema_init_cache()
    db_file = tmp_path / "cache_test.db"

    assert is_schema_initialized(db_file, environ={}, env_file=None) is False
    db_file.touch()
    mark_schema_initialized(db_file, environ={}, env_file=None)
    assert is_schema_initialized(db_file, environ={}, env_file=None) is True

    # If the local SQLite file is removed, cache must self-invalidate
    db_file.unlink()
    assert is_schema_initialized(db_file, environ={}, env_file=None) is False

    # :memory: is never cached
    mark_schema_initialized(":memory:", environ={}, env_file=None)
    assert is_schema_initialized(":memory:", environ={}, env_file=None) is False
    reset_schema_init_cache()