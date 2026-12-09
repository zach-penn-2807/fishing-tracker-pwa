"""Browser cookie bridge for zero-flash owner unlock persistence across reloads."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, MutableMapping
from typing import Any, Literal

import streamlit as st
import streamlit.components.v1 as components

from src.utils.auth import DEFAULT_TOKEN_TTL_SECONDS, OWNER_TOKEN_COOKIE_NAME

PENDING_COOKIE_ACTION_KEY = "auth_pending_cookie_action"
CookieActionKind = Literal["set", "clear"]

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SAFE_COOKIE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def read_owner_token_from_cookies(
    cookies: Mapping[str, Any] | None,
    *,
    cookie_name: str = OWNER_TOKEN_COOKIE_NAME,
) -> str | None:
    """Extract and trim the signed owner token from a cookie mapping, or return None."""
    if not cookies:
        return None
    raw = cookies.get(cookie_name)
    if raw is None:
        return None
    cleaned = str(raw).strip()
    return cleaned or None


def get_owner_cookie_token(
    *,
    cookie_name: str = OWNER_TOKEN_COOKIE_NAME,
) -> str | None:
    """Synchronously read the owner unlock cookie from Streamlit's request context."""
    try:
        cookies = st.context.cookies
    except Exception:
        return None
    return read_owner_token_from_cookies(cookies, cookie_name=cookie_name)


def _validate_cookie_name(cookie_name: str) -> str:
    if not _SAFE_COOKIE_NAME_RE.match(cookie_name):
        raise ValueError(f"Invalid cookie name: {cookie_name!r}")
    return cookie_name


def build_set_owner_cookie_html(
    token: str,
    *,
    max_age_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
    cookie_name: str = OWNER_TOKEN_COOKIE_NAME,
) -> str:
    """Build a minimal HTML/JS snippet that stores the owner cookie on the parent document."""
    safe_name = _validate_cookie_name(cookie_name)
    cleaned_token = token.strip()
    if not cleaned_token or not _SAFE_TOKEN_RE.match(cleaned_token):
        raise ValueError("Invalid owner token characters.")
    if max_age_seconds <= 0:
        raise ValueError("max_age_seconds must be a positive integer.")

    name_js = json.dumps(safe_name)
    token_js = json.dumps(cleaned_token)
    max_age = int(max_age_seconds)

    return f"""
<script>
(function() {{
  try {{
    var targetDoc = (window.parent && window.parent.document) ? window.parent.document : document;
    var proto = (window.parent && window.parent.location) ? window.parent.location.protocol : window.location.protocol;
    var secureFlag = proto === "https:" ? "; Secure" : "";
    targetDoc.cookie = {name_js} + "=" + {token_js} + "; Path=/; Max-Age={max_age}; SameSite=Lax" + secureFlag;
  }} catch (err) {{
    // Non-fatal fallback if browser blocks cross-frame cookie access
  }}
}})();
</script>
""".strip()


def build_clear_owner_cookie_html(
    *,
    cookie_name: str = OWNER_TOKEN_COOKIE_NAME,
) -> str:
    """Build a minimal HTML/JS snippet that expires the owner cookie on the parent document."""
    safe_name = _validate_cookie_name(cookie_name)
    name_js = json.dumps(safe_name)

    return f"""
<script>
(function() {{
  try {{
    var targetDoc = (window.parent && window.parent.document) ? window.parent.document : document;
    var proto = (window.parent && window.parent.location) ? window.parent.location.protocol : window.location.protocol;
    var secureFlag = proto === "https:" ? "; Secure" : "";
    targetDoc.cookie = {name_js} + "=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax" + secureFlag;
  }} catch (err) {{
    // Non-fatal fallback
  }}
}})();
</script>
""".strip()


def queue_set_owner_cookie(
    session_state: MutableMapping[str, Any],
    token: str,
    *,
    max_age_seconds: int = DEFAULT_TOKEN_TTL_SECONDS,
) -> None:
    """Queue a browser cookie write to execute on the next render after st.rerun()."""
    session_state[PENDING_COOKIE_ACTION_KEY] = ("set", token, int(max_age_seconds))


def queue_clear_owner_cookie(session_state: MutableMapping[str, Any]) -> None:
    """Queue a browser cookie deletion to execute on the next render after st.rerun()."""
    session_state[PENDING_COOKIE_ACTION_KEY] = ("clear", None, 0)


def pop_pending_cookie_action(
    session_state: MutableMapping[str, Any],
) -> tuple[CookieActionKind, str | None, int] | None:
    """Pop and return any queued cookie action from session_state."""
    action = session_state.pop(PENDING_COOKIE_ACTION_KEY, None)
    if not isinstance(action, tuple) or len(action) != 3:
        return None
    kind, token, max_age = action
    if kind not in ("set", "clear"):
        return None
    return kind, token, int(max_age)


def flush_pending_owner_cookie(
    session_state: MutableMapping[str, Any] | None = None,
    *,
    cookie_name: str = OWNER_TOKEN_COOKIE_NAME,
) -> bool:
    """Render any queued cookie set/clear script in a zero-height iframe.

    Returns True if a script was emitted, False if no action was pending.
    """
    state = st.session_state if session_state is None else session_state
    action = pop_pending_cookie_action(state)
    if action is None:
        return False

    kind, token, max_age = action
    if kind == "set" and token:
        html = build_set_owner_cookie_html(
            token,
            max_age_seconds=max_age,
            cookie_name=cookie_name,
        )
    else:
        html = build_clear_owner_cookie_html(cookie_name=cookie_name)

    components.html(html, height=0, width=0)
    return True