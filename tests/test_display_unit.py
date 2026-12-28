"""Headless unit tests for persisted lb/oz vs. kg display unit handling."""

from __future__ import annotations

from src.services.app_service import clear_environment_transient_state
from src.utils.formatting import (
    PRIMARY_UNIT_STATE_KEY,
    format_weight,
    get_primary_weight_unit,
    normalize_weight_unit,
)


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