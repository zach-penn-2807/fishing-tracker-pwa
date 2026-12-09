"""Unified database connection factory supporting local SQLite and Turso (libSQL)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from src.database.config import (
    DEFAULT_ENV_FILE,
    TursoConfig,
    format_turso_host,
    load_turso_config,
)
from src.database.env import LIVE_DB_PATH

StorageBackend = Literal["sqlite", "turso"]
TursoConnector = Callable[[str, str], Any]

_INITIALIZED_TARGETS: set[str] = set()


@dataclass(frozen=True)
class StorageTarget:
    """Safe, UI-ready description of the active storage backend (never includes secrets)."""

    backend: StorageBackend
    label: str
    target: str


class DictRow:
    """sqlite3.Row-compatible row supporting both name lookup (row['id']) and index lookup (row[0])."""

    def __init__(self, columns: tuple[str, ...], values: tuple[Any, ...]) -> None:
        self._columns = columns
        self._values = values
        self._index = {name: idx for idx, name in enumerate(columns)}

    def keys(self) -> tuple[str, ...]:
        return self._columns

    def __getitem__(self, key: str | int | slice) -> Any:
        if isinstance(key, (int, slice)):
            return self._values[key]
        return self._values[self._index[key]]

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __contains__(self, key: object) -> bool:
        return key in self._index

    def __eq__(self, other: object) -> bool:
        if isinstance(other, DictRow):
            return self._columns == other._columns and self._values == other._values
        if isinstance(other, dict):
            return dict(self) == other
        if isinstance(other, tuple):
            return self._values == other
        return NotImplemented

    def __repr__(self) -> str:
        return f"DictRow({dict(self)!r})"


def split_sql_statements(sql_script: str) -> list[str]:
    """Split a multi-statement SQL script into individual executable statements."""
    statements: list[str] = []
    buffer_lines: list[str] = []

    for line in sql_script.splitlines():
        stripped = line.strip()
        if not buffer_lines and (not stripped or stripped.startswith("--")):
            continue
        buffer_lines.append(line)
        candidate = "\n".join(buffer_lines)
        if sqlite3.complete_statement(candidate):
            cleaned = candidate.strip()
            if cleaned:
                statements.append(cleaned)
            buffer_lines = []

    remainder = "\n".join(buffer_lines).strip()
    if remainder:
        statements.append(remainder)

    return statements


class LibSQLCursorAdapter:
    """Wraps a libSQL cursor to return DictRow objects and expose sqlite3-style metadata."""

    def __init__(self, raw_cursor: Any) -> None:
        self._cursor = raw_cursor

    def _columns(self) -> tuple[str, ...]:
        desc = getattr(self._cursor, "description", None)
        if not desc:
            return ()
        return tuple(str(col[0]) for col in desc)

    def _wrap_row(self, row: Any) -> DictRow | None:
        if row is None:
            return None
        if isinstance(row, DictRow):
            return row
        return DictRow(self._columns(), tuple(row))

    def fetchone(self) -> DictRow | None:
        return self._wrap_row(self._cursor.fetchone())

    def fetchall(self) -> list[DictRow]:
        columns = self._columns()
        return [
            row if isinstance(row, DictRow) else DictRow(columns, tuple(row))
            for row in self._cursor.fetchall()
        ]

    def fetchmany(self, size: int | None = None) -> list[DictRow]:
        rows = (
            self._cursor.fetchmany()
            if size is None
            else self._cursor.fetchmany(size)
        )
        columns = self._columns()
        return [
            row if isinstance(row, DictRow) else DictRow(columns, tuple(row))
            for row in rows
        ]

    @property
    def lastrowid(self) -> int | None:
        return getattr(self._cursor, "lastrowid", None)

    @property
    def rowcount(self) -> int:
        value = getattr(self._cursor, "rowcount", -1)
        return int(value) if value is not None else -1

    @property
    def description(self) -> Any:
        return getattr(self._cursor, "description", None)


class LibSQLConnectionAdapter:
    """Wraps a libSQL connection so it matches stdlib sqlite3 semantics used across the app."""

    def __init__(self, raw_conn: Any) -> None:
        self._raw = raw_conn

    def execute(
        self,
        sql: str,
        parameters: Sequence[Any] = (),
    ) -> LibSQLCursorAdapter:
        raw_cursor = (
            self._raw.execute(sql, tuple(parameters))
            if parameters
            else self._raw.execute(sql)
        )
        return LibSQLCursorAdapter(raw_cursor)

    def executemany(
        self,
        sql: str,
        seq_of_parameters: Sequence[Sequence[Any]],
    ) -> LibSQLCursorAdapter:
        raw_cursor = self._raw.executemany(
            sql,
            [tuple(params) for params in seq_of_parameters],
        )
        return LibSQLCursorAdapter(raw_cursor)

    def executescript(self, sql_script: str) -> None:
        for statement in split_sql_statements(sql_script):
            self._raw.execute(statement)

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()

    def __enter__(self) -> LibSQLConnectionAdapter:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> Literal[False]:
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()
        return False


def _default_turso_connector(url: str, auth_token: str) -> Any:
    """Open a raw remote connection using the official libsql SDK."""
    import libsql

    return libsql.connect(url, auth_token=auth_token)


def is_live_db_target(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
) -> bool:
    """Return True when db_path refers to the canonical Live database (never Test/Demo/temp)."""
    if db_path is None:
        return True
    if str(db_path) == ":memory:":
        return False
    return Path(db_path).resolve() == Path(live_db_path).resolve()


def _resolve_turso_for_target(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> TursoConfig | None:
    """Return TursoConfig only when targeting Live mode AND Turso credentials are configured."""
    if not is_live_db_target(db_path, live_db_path=live_db_path):
        return None
    return load_turso_config(
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )


def should_use_turso(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> bool:
    """Return True if the connection factory will route this target to Turso Cloud."""
    return (
        _resolve_turso_for_target(
            db_path=db_path,
            live_db_path=live_db_path,
            environ=environ,
            env_file=env_file,
            allow_dotenv=allow_dotenv,
        )
        is not None
    )


def describe_storage_target(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> StorageTarget:
    """Describe whether a given db_path resolves to Turso Cloud or Local SQLite."""
    turso_cfg = _resolve_turso_for_target(
        db_path=db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    if turso_cfg is not None:
        host = format_turso_host(turso_cfg.url)
        return StorageTarget(
            backend="turso",
            label="Turso Cloud",
            target=host,
        )

    resolved_path = Path(db_path) if db_path is not None else Path(live_db_path)
    return StorageTarget(
        backend="sqlite",
        label="Local SQLite",
        target=str(resolved_path),
    )


def get_target_cache_key(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> str | None:
    """Return a stable cache key for lazy schema initialization (None for :memory:)."""
    if db_path is not None and str(db_path) == ":memory:":
        return None
    turso_cfg = _resolve_turso_for_target(
        db_path=db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    if turso_cfg is not None:
        return f"turso:{turso_cfg.url}"
    target = Path(db_path) if db_path is not None else Path(live_db_path)
    return f"sqlite:{target.resolve()}"


def is_schema_initialized(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> bool:
    """Return True if the target database has already completed v2.1 schema init in this process."""
    cache_key = get_target_cache_key(
        db_path=db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    if cache_key is None or cache_key not in _INITIALIZED_TARGETS:
        return False
    if cache_key.startswith("sqlite:"):
        target = Path(db_path) if db_path is not None else Path(live_db_path)
        if not target.exists():
            _INITIALIZED_TARGETS.discard(cache_key)
            return False
    return True


def mark_schema_initialized(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> None:
    """Record that v2.1 schema initialization has completed for the target database."""
    cache_key = get_target_cache_key(
        db_path=db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    if cache_key is not None:
        _INITIALIZED_TARGETS.add(cache_key)


def evict_schema_init_cache(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> None:
    """Remove a single target database from the in-process schema init cache."""
    cache_key = get_target_cache_key(
        db_path=db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    if cache_key is not None:
        _INITIALIZED_TARGETS.discard(cache_key)


def reset_schema_init_cache() -> None:
    """Clear the in-process lazy schema initialization cache (useful for tests)."""
    _INITIALIZED_TARGETS.clear()


def open_connection(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    turso_connector: TursoConnector | None = None,
) -> sqlite3.Connection | LibSQLConnectionAdapter:
    """Open a database connection routed to Turso (Live + configured) or local SQLite."""
    turso_cfg = _resolve_turso_for_target(
        db_path=db_path,
        live_db_path=live_db_path,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )
    if turso_cfg is not None:
        connector = turso_connector or _default_turso_connector
        raw_conn = connector(turso_cfg.url, turso_cfg.auth_token)
        adapter = LibSQLConnectionAdapter(raw_conn)
        adapter.execute("PRAGMA foreign_keys = ON;")
        return adapter

    target = Path(db_path) if db_path is not None else Path(live_db_path)
    if str(target) != ":memory:":
        target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn