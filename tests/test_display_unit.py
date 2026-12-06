"""Headless unit tests for persisted lb/oz vs. kg display unit handling."""

from __future__ import annotations

import inspect

import app
from src.ui.analytics_tab import render_analytics_tab
from src.ui.dev_tools_page import clear_environment_transient_state
from src.ui.formatting import (
    PRIMARY_UNIT_STATE_KEY,
    format_weight,
    get_primary_weight_unit,
    normalize_weight_unit,
)
from src.ui.log_tab import render_log_tab
from src.ui.sessions_tab import render_sessions_tab


def test_normalize_weight_unit_defaults_safely() -> None:
    assert normalize_weight_unit("kg") == "kg"
    assert normalize_weight_unit("KG") == "kg"
    assert normalize_weight_unit("lb") == "lb"
    assert normalize_weight_unit(None) == "lb"
    assert normalize_weight_unit("stone") == "lb"


def test_get_primary_weight_unit_persists_in_session_state() -> None:
    state: dict[str, object] = {}
    assert get_primary_weight_unit(state) == "lb"
    assert state[PRIMARY_UNIT_STATE_KEY] == "lb"

    state[PRIMARY_UNIT_STATE_KEY] = "kg"
    assert get_primary_weight_unit(state) == "kg"
    assert state[PRIMARY_UNIT_STATE_KEY] == "kg"


def test_primary_weight_unit_survives_environment_mode_switch() -> None:
    state: dict[str, object] = {
        PRIMARY_UNIT_STATE_KEY: "kg",
        "pending_catch_mismatch": {"dummy": True},
        "transfer_working_payload": {"sessions": []},
    }
    clear_environment_transient_state(state)

    assert state[PRIMARY_UNIT_STATE_KEY] == "kg"
    assert "pending_catch_mismatch" not in state


def test_format_weight_respects_primary_unit() -> None:
    grams = 10000  # 10.00 kg / 22 lb 1 oz
    assert format_weight(grams, "lb").startswith("22 lb 1 oz")
    assert format_weight(grams, "kg").startswith("10.00 kg")
    assert format_weight(grams, "kg", show_secondary=False) == "10.00 kg"
    assert format_weight(grams, "lb", show_secondary=False) == "22 lb 1 oz"


def test_all_three_tracker_tabs_accept_primary_unit() -> None:
    for fn in (render_log_tab, render_sessions_tab, render_analytics_tab):
        params = inspect.signature(fn).parameters
        assert "primary_unit" in params
        assert params["primary_unit"].default == "lb"


def test_display_unit_selector_does_not_mutate_widget_owned_key(monkeypatch) -> None:
    """Regression test for StreamlitWidgetAlreadyInstantiatedError."""
    locked_keys: set[str] = set()

    class GuardedSessionState(dict):
        def __setitem__(self, key: str, value: object) -> None:
            if key in locked_keys:
                raise RuntimeError(f"Cannot mutate widget-owned key {key!r} after instantiation")
            super().__setitem__(key, value)

    fake_state = GuardedSessionState()

    def fake_segmented_control(*_args, **kwargs) -> str:
        widget_key = kwargs.get("key")
        if widget_key:
            locked_keys.add(widget_key)
        return "kg"

    monkeypatch.setattr(app.st, "session_state", fake_state)
    monkeypatch.setattr(app.st, "segmented_control", fake_segmented_control)

    result = app._render_display_unit_selector()
    assert result == "kg"
    assert fake_state[PRIMARY_UNIT_STATE_KEY] == "kg"
    assert PRIMARY_UNIT_STATE_KEY not in locked_keys