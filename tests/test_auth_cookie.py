"""Headless unit tests for the zero-flash signed owner cookie bridge."""

from __future__ import annotations

import pytest

from src.ui import auth_cookie
from src.utils.auth import OWNER_TOKEN_COOKIE_NAME


def test_read_owner_token_from_cookies_handles_present_blank_and_missing() -> None:
    assert (
        auth_cookie.read_owner_token_from_cookies(
            {OWNER_TOKEN_COOKIE_NAME: "  v1.12345.abc.sig  "}
        )
        == "v1.12345.abc.sig"
    )
    assert auth_cookie.read_owner_token_from_cookies({OWNER_TOKEN_COOKIE_NAME: "   "}) is None
    assert auth_cookie.read_owner_token_from_cookies({"other_cookie": "xyz"}) is None
    assert auth_cookie.read_owner_token_from_cookies(None) is None


def test_build_set_owner_cookie_html_includes_security_attributes_and_rejects_bad_tokens() -> None:
    html = auth_cookie.build_set_owner_cookie_html(
        "v1.9999999999.a1b2c3.deadbeef",
        max_age_seconds=3600,
    )
    assert "<script>" in html
    assert "window.parent.document" in html
    assert OWNER_TOKEN_COOKIE_NAME in html
    assert "v1.9999999999.a1b2c3.deadbeef" in html
    assert "Max-Age=3600" in html
    assert "SameSite=Lax" in html
    assert 'proto === "https:" ? "; Secure" : ""' in html

    with pytest.raises(ValueError, match="Invalid owner token"):
        auth_cookie.build_set_owner_cookie_html("bad;token<script>")

    with pytest.raises(ValueError, match="positive integer"):
        auth_cookie.build_set_owner_cookie_html("v1.1.a.b", max_age_seconds=0)


def test_build_clear_owner_cookie_html_expires_cookie_immediately() -> None:
    html = auth_cookie.build_clear_owner_cookie_html()
    assert OWNER_TOKEN_COOKIE_NAME in html
    assert "Max-Age=0" in html
    assert "Expires=Thu, 01 Jan 1970 00:00:00 GMT" in html
    assert "SameSite=Lax" in html


def test_queue_and_flush_pending_owner_cookie_emits_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted: list[tuple[str, int, int]] = []

    def fake_html(body: str, height: int = 0, width: int = 0) -> None:
        emitted.append((body, height, width))

    monkeypatch.setattr(auth_cookie.components, "html", fake_html)

    state: dict[str, object] = {}

    # Nothing queued -> no-op
    assert auth_cookie.flush_pending_owner_cookie(state) is False
    assert emitted == []

    # Queue a set action -> flushes once, then clears queue
    auth_cookie.queue_set_owner_cookie(state, "v1.999.nonce.sig", max_age_seconds=7200)
    assert auth_cookie.flush_pending_owner_cookie(state) is True
    assert auth_cookie.flush_pending_owner_cookie(state) is False
    assert len(emitted) == 1
    assert "v1.999.nonce.sig" in emitted[0][0]
    assert emitted[0][1] == 0 and emitted[0][2] == 0

    # Queue a clear action -> flushes clear script once
    auth_cookie.queue_clear_owner_cookie(state)
    assert auth_cookie.flush_pending_owner_cookie(state) is True
    assert len(emitted) == 2
    assert "Max-Age=0" in emitted[1][0]