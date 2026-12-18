"""Headless unit tests for Step 10 Dev Tools AI status, state cleanup, and app.py wiring."""

from __future__ import annotations

from pathlib import Path

from src.ui.analytics_tab import (
    DEMO_NLQ_USED_COUNT_KEY,
    NLQ_ACTIVE_PAYLOAD_KEY,
    NLQ_QUESTION_INPUT_KEY,
)
from src.ui.dev_tools_page import (
    OWNER_UNLOCKED_STATE_KEY,
    TEST_MODE_STATE_KEY,
    clear_environment_transient_state,
    format_nlq_status,
)


def test_format_nlq_status_live_unset_and_demo_masking() -> None:
    live_configured = format_nlq_status(
        is_demo_mode=False,
        environ={"GEMINI_API_KEY": "secret-api-key-123"},
        allow_dotenv=False,
    )
    assert "gemini-3.5-flash-lite" in live_configured
    assert "secret-api-key-123" not in live_configured

    live_unset = format_nlq_status(
        is_demo_mode=False,
        environ={},
        allow_dotenv=False,
    )
    assert "Not Configured" in live_unset

    demo_configured = format_nlq_status(
        is_demo_mode=True,
        environ={"GEMINI_API_KEY": "secret-api-key-123"},
        allow_dotenv=False,
    )
    assert "Demo Mode" in demo_configured
    assert "3 AI questions" in demo_configured
    assert "gemini-3.5-flash-lite" not in demo_configured
    assert "secret-api-key-123" not in demo_configured


def test_clear_environment_transient_state_clears_nlq_display_but_preserves_demo_quota() -> None:
    state = {
        TEST_MODE_STATE_KEY: True,
        OWNER_UNLOCKED_STATE_KEY: True,
        NLQ_ACTIVE_PAYLOAD_KEY: {"question": "Best bait?"},
        NLQ_QUESTION_INPUT_KEY: "Best bait?",
        DEMO_NLQ_USED_COUNT_KEY: 2,
    }

    removed = clear_environment_transient_state(state)

    assert NLQ_ACTIVE_PAYLOAD_KEY in removed
    assert NLQ_QUESTION_INPUT_KEY in removed
    assert state[TEST_MODE_STATE_KEY] is True
    assert state[OWNER_UNLOCKED_STATE_KEY] is True
    assert state[DEMO_NLQ_USED_COUNT_KEY] == 2


def test_app_py_wires_is_demo_mode_into_render_analytics_tab() -> None:
    app_source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert "render_analytics_tab(" in app_source
    assert "is_demo_mode=mode.is_demo_mode" in app_source