"""Headless tests verifying Dev Tools storage backend status labels."""

from __future__ import annotations

from pathlib import Path

from src.database.config import TURSO_TOKEN_ENV, TURSO_URL_ENV
from src.database.env import LIVE_DB_PATH, TEST_DB_PATH
from src.services.app_service import format_storage_status


def test_live_storage_status_shows_turso_host_without_leaking_token() -> None:
    secret_token = "eyJhbGciOiJFZERTQSJ9.super-secret-token"
    env = {
        TURSO_URL_ENV: "libsql://dad-fishing-live.turso.io",
        TURSO_TOKEN_ENV: secret_token,
    }

    status = format_storage_status(LIVE_DB_PATH, environ=env, env_file=None)

    assert status == "Turso Cloud (dad-fishing-live.turso.io)"
    assert secret_token not in status


def test_live_storage_status_falls_back_to_local_sqlite_when_turso_unset() -> None:
    status = format_storage_status(LIVE_DB_PATH, environ={}, env_file=None)

    assert status == f"Local SQLite ({LIVE_DB_PATH})"


def test_test_and_demo_storage_status_always_show_local_sqlite(tmp_path: Path) -> None:
    env = {
        TURSO_URL_ENV: "libsql://dad-fishing-live.turso.io",
        TURSO_TOKEN_ENV: "secret-token",
    }
    demo_path = tmp_path / "fishing_demo.db"

    test_status = format_storage_status(TEST_DB_PATH, environ=env, env_file=None)
    demo_status = format_storage_status(demo_path, environ=env, env_file=None)

    assert test_status == f"Local SQLite ({TEST_DB_PATH})"
    assert demo_status == f"Local SQLite ({demo_path})"