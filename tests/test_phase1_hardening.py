"""Headless unit tests for Frontend Migration Phase 1 hardening.

Covers:
1. Shared mtime/size-cached .env loader (src/utils/env_loader.py).
2. Canonical v2.1 schema parity and 9 indexes across db.py & transfer_db.py.
3. R2MediaBackend boto3 client reuse & bounded weather caches.
"""

from __future__ import annotations

import inspect
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from src.database import connection, db, transfer_db
from src.database.schema import CANONICAL_INDEX_NAMES, CATCHES_V21_COLUMNS
from src.utils import media, weather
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


class _FakeS3Client:
    def __init__(self, client_id: int) -> None:
        self.client_id = client_id
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        self.objects[(Bucket, Key)] = Body

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": BytesIO(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.objects.pop((Bucket, Key), None)


def _sample_png_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(27, 127, 92))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_r2_media_backend_reuses_cached_boto3_client_and_respects_injection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    media.clear_r2_client_cache()
    created_clients: list[_FakeS3Client] = []

    def fake_boto3_client(service_name: str, **kwargs: Any) -> _FakeS3Client:
        assert service_name == "s3"
        client = _FakeS3Client(len(created_clients) + 1)
        created_clients.append(client)
        return client

    monkeypatch.setattr(media.boto3, "client", fake_boto3_client)

    live_db = tmp_path / "fishing.db"
    r2_env = {
        media.R2_ENDPOINT_ENV: "https://acct.r2.cloudflarestorage.com",
        media.R2_ACCESS_KEY_ENV: "key-1",
        media.R2_SECRET_KEY_ENV: "secret-1",
        media.R2_BUCKET_ENV: "carp-bucket",
    }

    # Upload + load + delete reuse the exact same cached boto3 client
    photo_key = media.upload_catch_photo(
        _sample_png_bytes(),
        db_path=live_db,
        live_db_path=live_db,
        environ=r2_env,
        allow_dotenv=False,
    )
    loaded = media.load_catch_photo(
        photo_key,
        db_path=live_db,
        live_db_path=live_db,
        environ=r2_env,
        allow_dotenv=False,
    )
    deleted = media.delete_catch_photo(
        photo_key,
        db_path=live_db,
        live_db_path=live_db,
        environ=r2_env,
        allow_dotenv=False,
    )
    assert loaded is not None and len(loaded) > 0
    assert deleted is True
    assert len(created_clients) == 1

    # Different credentials or timeout allocate a separate cached client
    cfg_a = media.R2Config(
        endpoint_url=r2_env[media.R2_ENDPOINT_ENV],
        access_key_id="key-1",
        secret_access_key="secret-1",
        bucket_name="carp-bucket",
    )
    cfg_b = media.R2Config(
        endpoint_url=r2_env[media.R2_ENDPOINT_ENV],
        access_key_id="key-1",
        secret_access_key="secret-rotated",
        bucket_name="carp-bucket",
    )
    backend_same = media.R2MediaBackend(cfg_a)
    backend_diff_timeout = media.R2MediaBackend(cfg_a, timeout_seconds=10)
    backend_diff_secret = media.R2MediaBackend(cfg_b)

    assert backend_same._client is created_clients[0]
    assert backend_diff_timeout._client is not created_clients[0]
    assert backend_diff_secret._client is not created_clients[0]
    assert len(created_clients) == 3

    # Explicitly injected s3_client bypasses the shared cache completely
    injected = _FakeS3Client(999)
    backend_injected = media.R2MediaBackend(cfg_a, s3_client=injected)
    assert backend_injected._client is injected
    assert len(created_clients) == 3

    media.clear_r2_client_cache()


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_weather_caches_enforce_max_entries_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    assert weather.MAX_WEATHER_CACHE_ENTRIES == 256
    assert weather.MAX_CONDITIONS_WINDOW_CACHE_ENTRIES == 64

    weather.clear_weather_cache()
    monkeypatch.setattr(weather, "MAX_WEATHER_CACHE_ENTRIES", 2)
    monkeypatch.setattr(weather, "MAX_CONDITIONS_WINDOW_CACHE_ENTRIES", 2)

    catch_calls = 0

    def fake_catch_opener(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
        nonlocal catch_calls
        catch_calls += 1
        return _FakeHttpResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T06:00", "2026-06-15T12:00"],
                    "pressure_msl": [1010.0, 1012.0],
                    "wind_speed_10m": [5.0, 8.0],
                    "wind_direction_10m": [180.0, 225.0],
                    "temperature_2m": [15.0, 19.0],
                }
            }
        )

    now_utc = datetime(2026, 6, 15, 13, 0, tzinfo=UTC)
    weather.fetch_weather_for_catch(
        "2026-06-15T12:00:00Z", 51.10, -0.10, now=now_utc, opener=fake_catch_opener, now_monotonic=100.0
    )
    weather.fetch_weather_for_catch(
        "2026-06-15T12:00:00Z", 52.20, -0.20, now=now_utc, opener=fake_catch_opener, now_monotonic=200.0
    )
    weather.fetch_weather_for_catch(
        "2026-06-15T12:00:00Z", 53.30, -0.30, now=now_utc, opener=fake_catch_opener, now_monotonic=300.0
    )
    assert len(weather._CATCH_WEATHER_CACHE) == 2
    assert catch_calls == 3

    # Newest entry hits cache; evicted oldest entry refetches
    weather.fetch_weather_for_catch(
        "2026-06-15T12:00:00Z", 53.30, -0.30, now=now_utc, opener=fake_catch_opener, now_monotonic=310.0
    )
    assert catch_calls == 3
    weather.fetch_weather_for_catch(
        "2026-06-15T12:00:00Z", 51.10, -0.10, now=now_utc, opener=fake_catch_opener, now_monotonic=320.0
    )
    assert catch_calls == 4
    assert len(weather._CATCH_WEATHER_CACHE) == 2

    # Same bounded enforcement for _CONDITIONS_WINDOW_CACHE
    window_calls = 0

    def fake_window_opener(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
        nonlocal window_calls
        window_calls += 1
        return _FakeHttpResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T12:00"],
                    "pressure_msl": [1015.0],
                    "wind_speed_10m": [7.0],
                    "wind_direction_10m": [90.0],
                    "temperature_2m": [18.0],
                }
            }
        )

    weather.fetch_conditions_window(51.10, -0.10, opener=fake_window_opener, now_monotonic=100.0)
    weather.fetch_conditions_window(52.20, -0.20, opener=fake_window_opener, now_monotonic=200.0)
    weather.fetch_conditions_window(53.30, -0.30, opener=fake_window_opener, now_monotonic=300.0)
    assert len(weather._CONDITIONS_WINDOW_CACHE) == 2
    assert window_calls == 3

    # Newest hits cache; oldest was evicted
    weather.fetch_conditions_window(53.30, -0.30, opener=fake_window_opener, now_monotonic=310.0)
    assert window_calls == 3
    weather.fetch_conditions_window(51.10, -0.10, opener=fake_window_opener, now_monotonic=320.0)
    assert window_calls == 4
    assert len(weather._CONDITIONS_WINDOW_CACHE) == 2

    weather.clear_weather_cache()
