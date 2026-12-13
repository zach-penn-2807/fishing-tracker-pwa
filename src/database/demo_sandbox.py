"""Per-session isolated SQLite demo sandbox provisioning and automatic cleanup."""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterable, MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.connection import evict_schema_init_cache
from src.database.db import clear_test_database, init_db
from src.database.env import (
    DEMO_SESSIONS_DIR,
    LIVE_DB_PATH,
    assert_not_live_db,
    is_demo_db_path,
)
from src.database.transfer_db import ImportReport
from src.utils.media import cleanup_demo_sandbox_media
from src.utils.seeder import seed_test_database

DEMO_DB_PREFIX = "demo_"
DEMO_DB_SUFFIX = ".db"
DEFAULT_MAX_AGE_SECONDS = 60 * 60  # 60 minutes idle expiry
DEFAULT_MAX_SANDBOX_FILES = 25

DEMO_SESSION_ID_STATE_KEY = "demo_sandbox_session_id"
DEMO_DB_PATH_STATE_KEY = "demo_sandbox_db_path"

_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


def _now_unix(now: datetime | None = None) -> float:
    current = datetime.now(UTC) if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.timestamp()


def build_demo_db_path(
    session_id: str,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
) -> Path:
    """Return a validated, safe SQLite path for a visitor's Demo sandbox."""
    cleaned = session_id.strip()
    if not _SAFE_SESSION_ID_RE.match(cleaned):
        raise ValueError(f"Invalid demo session identifier: {session_id!r}")
    return Path(demo_dir) / f"{DEMO_DB_PREFIX}{cleaned}{DEMO_DB_SUFFIX}"


def touch_demo_sandbox(
    db_path: Path | str,
    *,
    now: datetime | None = None,
) -> None:
    """Update a demo sandbox file's modification time to mark it active."""
    target = Path(db_path)
    if not target.exists():
        return
    ts = _now_unix(now)
    os.utime(target, (ts, ts))


def _remove_sqlite_file_group(db_path: Path) -> bool:
    """Delete a SQLite database file, sidecars, sandbox media folder, and evict init cache."""
    removed_main = False
    try:
        db_path.unlink()
        removed_main = True
    except FileNotFoundError:
        pass

    for suffix in _SQLITE_SIDECAR_SUFFIXES:
        sidecar = Path(f"{db_path}{suffix}")
        try:
            sidecar.unlink()
        except FileNotFoundError:
            pass

    cleanup_demo_sandbox_media(db_path, demo_dir=db_path.parent)
    evict_schema_init_cache(db_path)
    return removed_main


def _list_demo_files(demo_dir: Path) -> list[Path]:
    """Return all demo_*.db files inside demo_dir."""
    if not demo_dir.exists():
        return []
    return [
        path
        for path in demo_dir.glob(f"{DEMO_DB_PREFIX}*{DEMO_DB_SUFFIX}")
        if path.is_file()
    ]


def cleanup_demo_sandboxes(
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    *,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
    max_files: int = DEFAULT_MAX_SANDBOX_FILES,
    preserve_paths: Iterable[Path | str] = (),
    now: datetime | None = None,
) -> list[Path]:
    """Delete idle and excess demo sandbox SQLite files to bound container storage.

    1. Removes any non-preserved demo file untouched for longer than ``max_age_seconds``.
    2. If total remaining files still exceed ``max_files``, removes the oldest
       non-preserved files until at most ``max_files`` remain.
    """
    root = Path(demo_dir)
    if not root.exists():
        return []

    preserved = {Path(p).resolve() for p in preserve_paths}
    now_ts = _now_unix(now)
    deleted: list[Path] = []
    remaining: list[tuple[float, Path]] = []

    for db_file in _list_demo_files(root):
        resolved = db_file.resolve()
        try:
            mtime = db_file.stat().st_mtime
        except FileNotFoundError:
            continue

        is_expired = (now_ts - mtime) > max_age_seconds
        if is_expired and resolved not in preserved:
            if _remove_sqlite_file_group(db_file):
                deleted.append(db_file)
            continue

        remaining.append((mtime, db_file))

    if max_files >= 0 and len(remaining) > max_files:
        # Sort oldest first so least-recently-used sandboxes are evicted first
        remaining.sort(key=lambda item: (item[0], item[1].name))
        excess = len(remaining) - max_files
        for _, db_file in remaining:
            if excess <= 0:
                break
            if db_file.resolve() in preserved:
                continue
            if _remove_sqlite_file_group(db_file):
                deleted.append(db_file)
                excess -= 1

    return deleted


def provision_demo_sandbox(
    session_state: MutableMapping[str, Any],
    *,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    live_db_path: Path | str = LIVE_DB_PATH,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
    max_files: int = DEFAULT_MAX_SANDBOX_FILES,
    session_count: int | None = None,
    rng_seed: int | None = None,
    now: datetime | None = None,
) -> Path:
    """Return this visitor's isolated Demo SQLite path, creating and seeding it if needed."""
    root = Path(demo_dir)
    existing_raw = session_state.get(DEMO_DB_PATH_STATE_KEY)
    if existing_raw:
        existing_path = Path(existing_raw)
        if existing_path.exists() and is_demo_db_path(existing_path, demo_dir=root):
            touch_demo_sandbox(existing_path, now=now)
            cleanup_demo_sandboxes(
                demo_dir=root,
                max_age_seconds=max_age_seconds,
                max_files=max_files,
                preserve_paths=[existing_path],
                now=now,
            )
            return existing_path

    root.mkdir(parents=True, exist_ok=True)
    # Enforce ceiling BEFORE creating the new file so total count never exceeds max_files
    cleanup_demo_sandboxes(
        demo_dir=root,
        max_age_seconds=max_age_seconds,
        max_files=max(0, max_files - 1),
        now=now,
    )

    session_id = uuid.uuid4().hex[:16]
    new_path = build_demo_db_path(session_id, demo_dir=root)
    assert_not_live_db(new_path, live_db_path=live_db_path)

    init_db(new_path)
    seed_test_database(
        db_path=new_path,
        live_db_path=live_db_path,
        session_count=session_count,
        rng_seed=rng_seed,
    )
    touch_demo_sandbox(new_path, now=now)

    session_state[DEMO_SESSION_ID_STATE_KEY] = session_id
    session_state[DEMO_DB_PATH_STATE_KEY] = str(new_path)
    return new_path


def reset_demo_sandbox(
    db_path: Path | str,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    session_count: int | None = None,
    rng_seed: int | None = None,
    now: datetime | None = None,
) -> ImportReport:
    """Replace a visitor's Demo sandbox with freshly randomised sample sessions and clear photos."""
    assert_not_live_db(db_path, live_db_path=live_db_path)
    target = Path(db_path)
    cleanup_demo_sandbox_media(target, demo_dir=target.parent)
    report = seed_test_database(
        db_path=target,
        live_db_path=live_db_path,
        session_count=session_count,
        rng_seed=rng_seed,
    )
    touch_demo_sandbox(target, now=now)
    return report


def clear_demo_sandbox(
    db_path: Path | str,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    now: datetime | None = None,
) -> None:
    """Clear all rows and local photos inside a visitor's Demo sandbox without touching Live."""
    assert_not_live_db(db_path, live_db_path=live_db_path)
    target = Path(db_path)
    cleanup_demo_sandbox_media(target, demo_dir=target.parent)
    clear_test_database(db_path=target, live_db_path=live_db_path)
    touch_demo_sandbox(target, now=now)


def release_demo_sandbox(
    session_state: MutableMapping[str, Any],
    *,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
) -> bool:
    """Immediately delete this visitor's Demo sandbox file and photos (e.g., unlocking Live)."""
    raw_path = session_state.pop(DEMO_DB_PATH_STATE_KEY, None)
    session_state.pop(DEMO_SESSION_ID_STATE_KEY, None)
    if not raw_path:
        return False
    target = Path(raw_path)
    if not is_demo_db_path(target, demo_dir=demo_dir):
        return False
    return _remove_sqlite_file_group(target)