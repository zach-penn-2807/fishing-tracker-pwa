"""Headless wiring tests for offline bridge integration in app.py and dev_tools_page.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import app
from src.ui import dev_tools_page
from src.ui.offline_bridge import OFFLINE_BRIDGE_TRANSIENT_KEYS
from src.utils.auth import AuthConfig


class _DummyNav:
    def run(self) -> None:
        return None


class _DummyExpander:
    def __enter__(self) -> _DummyExpander:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _run_main_with_mode(monkeypatch, mode: app.AppModeContext) -> dict[str, Any]:
    recorded: dict[str, Any] = {}

    monkeypatch.setattr(app.st, "set_page_config", lambda **_kwargs: None)
    monkeypatch.setattr(app.st, "Page", lambda fn, **_kwargs: fn)
    monkeypatch.setattr(app.st, "navigation", lambda _pages, **_kwargs: _DummyNav())
    monkeypatch.setattr(app, "_get_active_mode", lambda: mode)
    monkeypatch.setattr(app, "init_db", lambda _path: None)
    monkeypatch.setattr(app, "flush_pending_owner_cookie", lambda: False)
    monkeypatch.setattr(app, "_apply_outdoor_mobile_styles", lambda: None)
    monkeypatch.setattr(
        app,
        "inject_pwa_head",
        lambda *, enable_service_worker=True: recorded.setdefault(
            "enable_service_worker", enable_service_worker
        ),
    )
    monkeypatch.setattr(
        app,
        "run_offline_auto_sync",
        lambda *, db_path, is_demo_mode=False: recorded.setdefault(
            "auto_sync", (db_path, is_demo_mode)
        ),
    )

    app.main()
    return recorded


def test_app_main_disables_sw_and_auto_sync_in_demo_mode(monkeypatch, tmp_path: Path) -> None:
    demo_mode = app.AppModeContext(
        public_demo_enabled=True,
        is_demo_mode=True,
        is_test_mode=False,
        active_db_path=tmp_path / "demo.db",
        auth_config=AuthConfig(public_demo_enabled=True, pin_hash="pbkdf2_sha256$1$a$b"),
    )
    recorded = _run_main_with_mode(monkeypatch, demo_mode)

    assert recorded["enable_service_worker"] is False
    assert recorded["auto_sync"] == (tmp_path / "demo.db", True)


def test_app_main_enables_sw_and_auto_sync_in_live_mode(monkeypatch, tmp_path: Path) -> None:
    live_mode = app.AppModeContext(
        public_demo_enabled=True,
        is_demo_mode=False,
        is_test_mode=False,
        active_db_path=tmp_path / "fishing.db",
        auth_config=AuthConfig(public_demo_enabled=True, pin_hash="pbkdf2_sha256$1$a$b"),
    )
    recorded = _run_main_with_mode(monkeypatch, live_mode)

    assert recorded["enable_service_worker"] is True
    assert recorded["auto_sync"] == (tmp_path / "fishing.db", False)


def test_clear_environment_transient_state_clears_offline_bridge_keys() -> None:
    state: dict[str, Any] = {
        dev_tools_page.TEST_MODE_STATE_KEY: True,
        dev_tools_page.OWNER_UNLOCKED_STATE_KEY: True,
        "unrelated_key": "keep",
    }
    for key in OFFLINE_BRIDGE_TRANSIENT_KEYS:
        state[key] = "temp"

    removed = dev_tools_page.clear_environment_transient_state(state)

    for key in OFFLINE_BRIDGE_TRANSIENT_KEYS:
        assert key in removed
        assert key not in state
    assert state[dev_tools_page.TEST_MODE_STATE_KEY] is True
    assert state[dev_tools_page.OWNER_UNLOCKED_STATE_KEY] is True
    assert state["unrelated_key"] == "keep"


def test_owner_access_section_renders_pending_queue_notice_only_in_demo_mode(monkeypatch) -> None:
    notice_calls: list[bool] = []
    monkeypatch.setattr(dev_tools_page.st, "divider", lambda: None)
    monkeypatch.setattr(dev_tools_page.st, "expander", lambda *_a, **_kw: _DummyExpander())
    monkeypatch.setattr(dev_tools_page.st, "caption", lambda *_a, **_kw: None)
    monkeypatch.setattr(dev_tools_page.st, "button", lambda *_a, **_kw: False)
    monkeypatch.setattr(
        dev_tools_page,
        "render_demo_pending_queue_notice",
        lambda: notice_calls.append(True),
    )

    cfg = AuthConfig(public_demo_enabled=True, pin_hash=None)

    dev_tools_page._render_owner_access_section(is_demo_mode=True, auth_config=cfg)
    assert len(notice_calls) == 1

    dev_tools_page._render_owner_access_section(is_demo_mode=False, auth_config=cfg)
    assert len(notice_calls) == 1