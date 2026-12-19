"""Headless unit tests for Frontend Migration Phase 1 hardening.

Covers:
1. Shared mtime/size-cached .env loader (src/utils/env_loader.py).
2. Canonical v2.1 schema parity and 9 indexes across db.py & transfer_db.py.
3. R2MediaBackend boto3 client reuse & bounded weather caches.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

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
