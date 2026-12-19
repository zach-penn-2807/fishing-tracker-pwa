"""Shared, mtime-cached .env loader with automatic pytest suppression."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path

DEFAULT_ENV_FILE = Path(".env")
_MAX_CACHED_ENV_FILES = 32

_ENV_CACHE_LOCK = threading.Lock()
_ENV_FILE_CACHE: dict[Path, tuple[tuple[int, int], dict[str, str]]] = {}


def is_running_under_pytest(environ: Mapping[str, str] | None = None) -> bool:
    """Return True when executing inside a pytest run."""
    env_map = os.environ if environ is None else environ
    return "PYTEST_CURRENT_TEST" in env_map


def _parse_env_text(raw_text: str) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from .env text without external dependencies."""
    parsed: dict[str, str] = {}
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and (
            (value.startswith('"') and value.endswith('"'))
            or (value.startswith("'") and value.endswith("'"))
        ):
            value = value[1:-1]

        if key:
            parsed[key] = value

    return parsed


def clear_env_file_cache() -> None:
    """Clear the in-process parsed .env file cache (primarily for tests)."""
    with _ENV_CACHE_LOCK:
        _ENV_FILE_CACHE.clear()


def load_env_file_cached(env_file: Path | str) -> dict[str, str]:
    """Parse a local .env file, caching results by resolved path and (mtime_ns, size)."""
    path = Path(env_file)
    try:
        resolved = path.resolve()
        stat_result = resolved.stat()
    except OSError:
        with _ENV_CACHE_LOCK:
            try:
                _ENV_FILE_CACHE.pop(path.resolve(), None)
            except OSError:
                pass
        return {}

    stamp = (stat_result.st_mtime_ns, stat_result.st_size)
    with _ENV_CACHE_LOCK:
        cached = _ENV_FILE_CACHE.get(resolved)
        if cached is not None and cached[0] == stamp:
            return dict(cached[1])

    try:
        raw_text = resolved.read_text(encoding="utf-8")
    except OSError:
        with _ENV_CACHE_LOCK:
            _ENV_FILE_CACHE.pop(resolved, None)
        return {}

    parsed = _parse_env_text(raw_text)
    with _ENV_CACHE_LOCK:
        if resolved not in _ENV_FILE_CACHE and len(_ENV_FILE_CACHE) >= _MAX_CACHED_ENV_FILES:
            oldest_path = next(iter(_ENV_FILE_CACHE))
            _ENV_FILE_CACHE.pop(oldest_path, None)
        _ENV_FILE_CACHE[resolved] = (stamp, parsed)

    return dict(parsed)


def get_env_values(
    keys: Iterable[str],
    *,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
) -> dict[str, str]:
    """Resolve multiple env keys with os.environ > .env precedence and pytest suppression."""
    env_map = os.environ if environ is None else environ
    resolved_keys = list(keys)
    values = {key: str(env_map.get(key, "")).strip() for key in resolved_keys}

    use_dotenv = (
        not is_running_under_pytest(env_map) if allow_dotenv is None else allow_dotenv
    )
    if use_dotenv and env_file is not None and any(not val for val in values.values()):
        dotenv_values = load_env_file_cached(env_file)
        for key, current in values.items():
            if not current:
                values[key] = dotenv_values.get(key, "").strip()

    return values


def get_env_value(
    key: str,
    *,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    default: str = "",
) -> str:
    """Resolve a single env key with os.environ > .env precedence and pytest suppression."""
    value = get_env_values(
        (key,),
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
    )[key]
    return value if value else default
