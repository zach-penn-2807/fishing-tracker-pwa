"""Headless unit tests for ntfy.sh owner security notifications."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import URLError

from src.services.app_service import handle_owner_unlock_submit
from src.utils.auth import hash_passphrase
from src.utils.notifications import (
    OWNER_NOTIFY_NTFY_URL_ENV,
    NotificationConfig,
    is_valid_ntfy_url,
    load_notification_config,
    notify_owner_lockout_triggered,
    notify_owner_login_success,
)


class _FakeResponse:
    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        return None


def test_load_notification_config_and_url_validation(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"{OWNER_NOTIFY_NTFY_URL_ENV}=https://ntfy.sh/carp-secret-topic-99\n",
        encoding="utf-8",
    )

    # Reads from .env when allowed
    cfg = load_notification_config(environ={}, env_file=env_file, allow_dotenv=True)
    assert cfg == NotificationConfig(ntfy_url="https://ntfy.sh/carp-secret-topic-99")

    # Suppressed automatically under pytest
    pytest_cfg = load_notification_config(
        environ={"PYTEST_CURRENT_TEST": "tests/test_notifications.py::test_x"},
        env_file=env_file,
    )
    assert pytest_cfg is None

    # Invalid URLs rejected safely (returns None instead of raising)
    assert is_valid_ntfy_url("https://ntfy.sh/") is False
    assert is_valid_ntfy_url("ftp://ntfy.sh/topic") is False
    assert is_valid_ntfy_url("not-a-url") is False
    assert (
        load_notification_config(
            environ={OWNER_NOTIFY_NTFY_URL_ENV: "https://ntfy.sh/"},
            allow_dotenv=False,
        )
        is None
    )


def test_notify_owner_login_success_builds_expected_ntfy_request() -> None:
    captured: list[tuple[Any, float]] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        captured.append((req, timeout))
        return _FakeResponse(status=200)

    cfg = NotificationConfig(ntfy_url="https://ntfy.sh/my-private-topic")
    ts = datetime(2026, 12, 9, 14, 45, 0, tzinfo=UTC)

    ok = notify_owner_login_success(now=ts, config=cfg, timeout_seconds=2.5, opener=fake_opener)
    assert ok is True
    assert len(captured) == 1

    req, timeout = captured[0]
    assert req.full_url == "https://ntfy.sh/my-private-topic"
    assert req.get_method() == "POST"
    assert timeout == 2.5
    assert req.headers["Title"] == "Dad Fishing PWA: Owner Login"
    assert req.headers["Priority"] == "default"
    assert "2026-12-09 14:45:00 UTC" in req.data.decode("utf-8")


def test_notify_owner_lockout_triggered_uses_high_priority() -> None:
    captured: list[Any] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        captured.append(req)
        return _FakeResponse(status=200)

    cfg = NotificationConfig(ntfy_url="https://ntfy.sh/my-private-topic")
    ts = datetime(2026, 12, 9, 15, 0, 0, tzinfo=UTC)

    ok = notify_owner_lockout_triggered(
        failed_attempts=3,
        lockout_seconds=60,
        now=ts,
        config=cfg,
        opener=fake_opener,
    )
    assert ok is True
    assert len(captured) == 1
    req = captured[0]
    assert req.headers["Priority"] == "high"
    assert "rotating_light" in req.headers["Tags"]
    body = req.data.decode("utf-8")
    assert "3 failed Owner Access attempts" in body
    assert "60s lockout" in body


def test_send_ntfy_alert_never_raises_on_network_failure() -> None:
    def failing_opener(req: Any, timeout: float = 0.0) -> Any:
        raise URLError("timed out")

    cfg = NotificationConfig(ntfy_url="https://ntfy.sh/my-private-topic")
    assert notify_owner_login_success(config=cfg, opener=failing_opener) is False


def test_handle_owner_unlock_notifies_on_lockout_once_and_on_success(tmp_path: Path) -> None:
    events: list[str] = []

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        events.append(req.headers["Title"])
        return _FakeResponse(status=200)

    cfg = NotificationConfig(ntfy_url="https://ntfy.sh/my-private-topic")
    stored_hash = hash_passphrase("carp-alert-pass", iterations=1000)
    state: dict[str, Any] = {}
    t0 = datetime(2026, 12, 9, 16, 0, 0, tzinfo=UTC)

    # Attempts 1 & 2 -> no alert yet
    handle_owner_unlock_submit(
        "wrong1", stored_hash, state, demo_dir=tmp_path, now=t0, notify_config=cfg, notify_opener=fake_opener
    )
    handle_owner_unlock_submit(
        "wrong2", stored_hash, state, demo_dir=tmp_path, now=t0 + timedelta(seconds=2), notify_config=cfg, notify_opener=fake_opener
    )
    assert events == []

    # Attempt 3 -> triggers lockout and fires ONE lockout alert
    handle_owner_unlock_submit(
        "wrong3", stored_hash, state, demo_dir=tmp_path, now=t0 + timedelta(seconds=4), notify_config=cfg, notify_opener=fake_opener
    )
    assert events == ["Dad Fishing PWA: Owner Lockout Triggered"]

    # Attempt 4 while still locked -> does NOT spam another alert
    handle_owner_unlock_submit(
        "wrong4", stored_hash, state, demo_dir=tmp_path, now=t0 + timedelta(seconds=20), notify_config=cfg, notify_opener=fake_opener
    )
    assert events == ["Dad Fishing PWA: Owner Lockout Triggered"]

    # After 60s cooldown, valid login succeeds and fires ONE login alert
    res = handle_owner_unlock_submit(
        "carp-alert-pass",
        stored_hash,
        state,
        demo_dir=tmp_path,
        now=t0 + timedelta(seconds=70),
        notify_config=cfg,
        notify_opener=fake_opener,
    )
    assert res.success is True
    assert events == [
        "Dad Fishing PWA: Owner Lockout Triggered",
        "Dad Fishing PWA: Owner Login",
    ]


def test_owner_unlock_still_succeeds_even_if_ntfy_is_down(tmp_path: Path) -> None:
    def failing_opener(req: Any, timeout: float = 0.0) -> Any:
        raise TimeoutError("ntfy unreachable")

    cfg = NotificationConfig(ntfy_url="https://ntfy.sh/my-private-topic")
    stored_hash = hash_passphrase("carp-alert-pass", iterations=1000)
    state: dict[str, Any] = {}

    res = handle_owner_unlock_submit(
        "carp-alert-pass",
        stored_hash,
        state,
        demo_dir=tmp_path,
        notify_config=cfg,
        notify_opener=failing_opener,
    )
    assert res.success is True
    assert res.token is not None