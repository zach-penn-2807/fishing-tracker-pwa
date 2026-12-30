"""Pure stdlib Google OAuth 2.0 (Authorization Code + PKCE S256) and signed session helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from src.monitor.config import MonitorAuthConfig

MONITOR_OAUTH_STATE_COOKIE_NAME = "carp_monitor_oauth_state"
MONITOR_SESSION_COOKIE_NAME = "carp_monitor_session"
OAUTH_STATE_TTL_SECONDS = 10 * 60  # 10 minutes
_OAUTH_TOKEN_VERSION = "ms1"
_STATE_TOKEN_VERSION = "os1"
_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
_HTTP_TIMEOUT_SECONDS = 8.0

UrlOpener = Callable[..., Any]


class OAuthExchangeError(RuntimeError):
    """Raised when Google token exchange or userinfo verification fails."""


def _now_unix(now: datetime | None = None) -> float:
    current = datetime.now(UTC) if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.timestamp()


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(f"{encoded}{padding}".encode("ascii"))


def _derive_key(secret: str, purpose: str) -> bytes:
    return hashlib.sha256(f"carp-radar-monitor-{purpose}:{secret}".encode()).digest()


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a RFC 7636 PKCE (code_verifier, S256 code_challenge) pair."""
    verifier = _b64url_encode(secrets.token_bytes(32))
    challenge = _b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def generate_oauth_state() -> str:
    """Generate a cryptographically random OAuth CSRF state nonce."""
    return _b64url_encode(secrets.token_bytes(24))


def create_oauth_state_token(
    state: str,
    code_verifier: str,
    secret: str,
    *,
    ttl_seconds: int = OAUTH_STATE_TTL_SECONDS,
    now: datetime | None = None,
) -> str:
    """Sign an expiring state cookie binding the CSRF state nonce and PKCE code_verifier."""
    expires_at = int(_now_unix(now)) + max(60, int(ttl_seconds))
    body_raw = json.dumps(
        {"s": state, "v": code_verifier, "e": expires_at},
        separators=(",", ":"),
    ).encode("utf-8")
    body_b64 = _b64url_encode(body_raw)
    payload = f"{_STATE_TOKEN_VERSION}.{body_b64}"
    sig = hmac.new(
        _derive_key(secret, "oauth-state"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{sig}"


def verify_oauth_state_token(
    token: str | None,
    expected_state: str | None,
    secret: str,
    *,
    now: datetime | None = None,
) -> str | None:
    """Verify the signed state cookie against the callback query state; return code_verifier."""
    if not token or not expected_state or not secret:
        return None
    parts = token.strip().split(".")
    if len(parts) != 3:
        return None
    version, body_b64, provided_sig = parts
    if version != _STATE_TOKEN_VERSION or not body_b64 or not provided_sig:
        return None

    payload = f"{version}.{body_b64}"
    expected_sig = hmac.new(
        _derive_key(secret, "oauth-state"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, provided_sig.lower()):
        return None

    try:
        data = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None

    stored_state = str(data.get("s") or "")
    code_verifier = str(data.get("v") or "")
    expires_at = data.get("e")
    if (
        not stored_state
        or not code_verifier
        or not isinstance(expires_at, (int, float))
        or _now_unix(now) >= float(expires_at)
    ):
        return None
    if not hmac.compare_digest(stored_state, expected_state.strip()):
        return None
    return code_verifier


def build_google_authorize_url(
    config: MonitorAuthConfig,
    *,
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    """Build the Google OAuth 2.0 Authorization URL with PKCE S256 and minimal scopes."""
    params = {
        "client_id": config.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{_GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code_for_verified_email(
    config: MonitorAuthConfig,
    *,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    opener: UrlOpener | None = None,
) -> tuple[str, bool]:
    """Exchange an authorization code for a Google OIDC userinfo email and verified flag."""
    if not code or not code_verifier:
        raise OAuthExchangeError("Missing authorization code or PKCE verifier.")
    http_open = opener or urllib.request.urlopen

    token_body = urllib.parse.urlencode(
        {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "code": code,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
    ).encode("utf-8")
    token_req = urllib.request.Request(
        _GOOGLE_TOKEN_URL,
        data=token_body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )

    try:
        with http_open(token_req, timeout=_HTTP_TIMEOUT_SECONDS) as resp:
            token_payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise OAuthExchangeError("Failed to exchange Google authorization code.") from exc

    access_token = str(token_payload.get("access_token") or "").strip()
    if not access_token:
        raise OAuthExchangeError("Google token response did not include an access token.")

    userinfo_req = urllib.request.Request(
        _GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with http_open(userinfo_req, timeout=_HTTP_TIMEOUT_SECONDS) as resp:
            profile = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise OAuthExchangeError("Failed to verify Google account identity.") from exc

    email = str(profile.get("email") or "").strip().lower()
    email_verified = profile.get("email_verified") is True
    if not email:
        raise OAuthExchangeError("Google profile response did not include an email.")
    return email, email_verified


def is_email_allowed(email: str | None, allowed_emails: frozenset[str]) -> bool:
    """Constant-time allowlist membership check for normalized lowercase email addresses."""
    cleaned = (email or "").strip().lower()
    if not cleaned or not allowed_emails:
        return False
    matched = False
    for allowed in allowed_emails:
        if hmac.compare_digest(cleaned, allowed.strip().lower()):
            matched = True
    return matched


def create_monitor_session_token(
    email: str,
    secret: str,
    *,
    ttl_seconds: int,
    now: datetime | None = None,
) -> str:
    """Issue an HMAC-SHA256–signed session cookie token bound to the allowlisted email."""
    clean_email = email.strip().lower()
    expires_at = int(_now_unix(now)) + max(60, int(ttl_seconds))
    email_b64 = _b64url_encode(clean_email.encode("utf-8"))
    payload = f"{_OAUTH_TOKEN_VERSION}.{expires_at}.{email_b64}"
    sig = hmac.new(
        _derive_key(secret, "session"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{sig}"


def verify_monitor_session_token(
    token: str | None,
    secret: str,
    *,
    allowed_emails: frozenset[str],
    now: datetime | None = None,
) -> str | None:
    """Validate signature, expiration, and live allowlist membership on every request."""
    if not token or not secret or not allowed_emails:
        return None
    parts = token.strip().split(".")
    if len(parts) != 4:
        return None
    version, expires_str, email_b64, provided_sig = parts
    if version != _OAUTH_TOKEN_VERSION or not email_b64 or not provided_sig:
        return None

    try:
        expires_at = int(expires_str)
    except ValueError:
        return None
    if _now_unix(now) >= expires_at:
        return None

    payload = f"{version}.{expires_str}.{email_b64}"
    expected_sig = hmac.new(
        _derive_key(secret, "session"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, provided_sig.lower()):
        return None

    try:
        email = _b64url_decode(email_b64).decode("utf-8").strip().lower()
    except (ValueError, UnicodeDecodeError):
        return None

    if not is_email_allowed(email, allowed_emails):
        return None
    return email
