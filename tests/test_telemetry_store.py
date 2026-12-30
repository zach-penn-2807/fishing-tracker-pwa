"""Headless unit tests for the isolated Demo telemetry config, schema, helpers, and store."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.telemetry.config import (
    TELEMETRY_AUTH_TOKEN_ENV,
    TELEMETRY_DATABASE_URL_ENV,
    TELEMETRY_LOCAL_DB_PATH_ENV,
    TelemetryConfig,
    load_telemetry_config,
)
from src.telemetry.schema import TELEMETRY_INDEX_NAMES, ensure_telemetry_schema
from src.telemetry.store import (
    MAX_ACTIVE_SECONDS,
    MAX_QUESTION_LEN,
    NO_TELEMETRY_COOKIE_NAME,
    NO_TELEMETRY_HEADER_NAME,
    TelemetryStore,
    classify_device,
    extract_referrer_domain,
    hash_visitor_ip,
    is_bot_user_agent,
    is_telemetry_opted_out,
    normalize_landing_path,
    sanitize_nlq_question,
)


def test_load_telemetry_config_returns_none_when_unset_and_suppresses_dotenv(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"{TELEMETRY_DATABASE_URL_ENV}=libsql://ignored.turso.io\n"
        f"{TELEMETRY_AUTH_TOKEN_ENV}=ignored-token\n",
        encoding="utf-8",
    )
    # Inside pytest, .env is suppressed automatically unless allow_dotenv=True
    assert (
        load_telemetry_config(
            environ={"PYTEST_CURRENT_TEST": "tests/test_telemetry_store.py::test"},
            env_file=env_file,
        )
        is None
    )
    assert load_telemetry_config(env_file=env_file) is None

    loaded = load_telemetry_config(environ={}, env_file=env_file, allow_dotenv=True)
    assert loaded is not None
    assert loaded.is_turso is True
    assert "ignored.turso.io" in loaded.backend_label


def test_load_telemetry_config_fails_loud_on_partial_or_invalid_turso_config() -> None:
    with pytest.raises(ValueError, match="Incomplete telemetry configuration"):
        load_telemetry_config(environ={TELEMETRY_DATABASE_URL_ENV: "libsql://demo.turso.io"})

    with pytest.raises(ValueError, match="Incomplete telemetry configuration"):
        load_telemetry_config(environ={TELEMETRY_AUTH_TOKEN_ENV: "secret-token"})

    with pytest.raises(ValueError, match="Invalid TELEMETRY_DATABASE_URL"):
        load_telemetry_config(
            environ={
                TELEMETRY_DATABASE_URL_ENV: "ftp://bad.host",
                TELEMETRY_AUTH_TOKEN_ENV: "secret-token",
            }
        )


def test_load_telemetry_config_supports_local_sqlite_and_stable_turso_salt() -> None:
    local_cfg = load_telemetry_config(
        environ={TELEMETRY_LOCAL_DB_PATH_ENV: "data/telemetry_local.db"}
    )
    assert local_cfg is not None
    assert local_cfg.is_turso is False
    assert local_cfg.local_db_path == Path("data/telemetry_local.db")

    turso_a = load_telemetry_config(
        environ={
            TELEMETRY_DATABASE_URL_ENV: "libsql://carp-telemetry.turso.io",
            TELEMETRY_AUTH_TOKEN_ENV: "tok-abc",
        }
    )
    turso_b = load_telemetry_config(
        environ={
            TELEMETRY_DATABASE_URL_ENV: "libsql://carp-telemetry.turso.io",
            TELEMETRY_AUTH_TOKEN_ENV: "tok-abc",
        }
    )
    assert turso_a is not None and turso_b is not None
    assert turso_a.hash_salt == turso_b.hash_salt


def test_privacy_bot_device_and_referrer_helpers() -> None:
    h1 = hash_visitor_ip("203.0.113.10", b"salt-1")
    h2 = hash_visitor_ip("203.0.113.10", b"salt-1")
    h3 = hash_visitor_ip("203.0.113.11", b"salt-1")
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 16
    assert "203.0.113" not in h1

    assert is_bot_user_agent("GoogleHC/1.0") is True
    assert is_bot_user_agent("LinkedInBot/1.0 (compatible; Mozilla/5.0)") is True
    assert is_bot_user_agent("Slackbot-LinkExpanding 1.0") is True
    assert is_bot_user_agent("Discordbot/2.0") is True
    assert is_bot_user_agent("curl/8.5.0") is True
    assert is_bot_user_agent("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148") is False

    assert classify_device("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148") == "mobile"
    assert classify_device("Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X)") == "tablet"
    assert classify_device("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0") == "desktop"
    assert classify_device("") == "unknown"

    assert extract_referrer_domain("https://www.linkedin.com/feed/update/123?trk=abc") == "linkedin.com"
    assert extract_referrer_domain("https://carp-radar-demo.run.app/explore", self_hosts=["carp-radar-demo.run.app"]) == "direct"
    assert extract_referrer_domain("") == "direct"
    assert extract_referrer_domain("javascript:alert(1)") == "direct"

    assert normalize_landing_path("/explore/ask?foo=1") == "/explore"
    assert normalize_landing_path("/unknown/path") == "/"

    raw_q = "  What\x00 bait\nworks   best? " + ("x" * 250)
    sanitized = sanitize_nlq_question(raw_q)
    assert "\x00" not in sanitized
    assert "\n" not in sanitized
    assert len(sanitized) == MAX_QUESTION_LEN
    assert sanitized.endswith("…")

    assert is_telemetry_opted_out({NO_TELEMETRY_COOKIE_NAME: "1"}, {}) is True
    assert is_telemetry_opted_out({}, {NO_TELEMETRY_HEADER_NAME: "true"}) is True
    assert is_telemetry_opted_out({NO_TELEMETRY_COOKIE_NAME: "0"}, {}) is False


def test_schema_init_is_idempotent(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "telemetry_schema.db"
    conn = sqlite3.connect(db_path)
    try:
        ensure_telemetry_schema(conn)
        ensure_telemetry_schema(conn)
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        indexes = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index';").fetchall()
        }
        assert {"telemetry_visits", "telemetry_events", "telemetry_nlq_logs"}.issubset(tables)
        assert TELEMETRY_INDEX_NAMES.issubset(indexes)
    finally:
        conn.close()


def test_telemetry_store_records_idempotent_dwell_and_aggregates_ranges(tmp_path: Path) -> None:
    store = TelemetryStore.from_local_sqlite(tmp_path / "telemetry.db")
    try:
        base = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

        # Visit 1: today, mobile from linkedin.com
        assert store.record_visit(
            "sid_today_1",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            referrer="https://www.linkedin.com/posts/zach",
            landing_path="/",
            now=base - timedelta(hours=2),
        )
        # Beacon with higher dwell then stale lower dwell (MAX preserves 180)
        assert store.record_beacon(
            "sid_today_1",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            active_seconds=180,
            events=[("tab_view", "log"), ("tab_view", "explore"), ("subtab_view", "explore:ask")],
            now=base - timedelta(hours=1, minutes=55),
        )
        assert store.record_beacon(
            "sid_today_1",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            active_seconds=60,
            events=[],
            now=base - timedelta(hours=1, minutes=50),
        )
        assert store.record_feature_action(
            "sid_today_1",
            "nlq_preset:best_moon_phases",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            is_nlq_preset=True,
            now=base - timedelta(hours=1, minutes=45),
        )
        assert store.record_nlq_query(
            "sid_today_1",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            question="Best bait at Pit 2?",
            outcome="live_ok",
            from_cache=False,
            latency_ms=420,
            now=base - timedelta(hours=1, minutes=40),
        )
        assert store.record_nlq_query(
            "sid_today_1",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            question="Best bait at Pit 2?",
            outcome="cached_ok",
            from_cache=True,
            latency_ms=5,
            now=base - timedelta(hours=1, minutes=39),
        )
        assert store.record_nlq_query(
            "sid_today_1",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148",
            question="Extra question",
            outcome="demo_limit_reached",
            from_cache=False,
            latency_ms=2,
            now=base - timedelta(hours=1, minutes=38),
        )

        # Visit 2: 3 days ago, same visitor IP, desktop direct
        assert store.record_beacon(
            "sid_week_2",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0",
            active_seconds=MAX_ACTIVE_SECONDS + 5000,  # clamped to MAX_ACTIVE_SECONDS
            events=[("tab_view", "conditions")],
            now=base - timedelta(days=3),
        )
        assert store.record_feature_action(
            "sid_week_2",
            "catch_logged",
            client_ip="198.51.100.1",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0",
            now=base - timedelta(days=3),
        )

        # Visit 3: 45 days ago, distinct visitor
        assert store.record_visit(
            "sid_old_3",
            client_ip="198.51.100.99",
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) Safari/605.1",
            referrer="https://github.com/zach-penn-2807/fishing-tracker-pwa",
            landing_path="/sessions",
            now=base - timedelta(days=45),
        )

        s24 = store.get_dashboard_summary("24h", now=base)
        assert s24.total_visits == 1
        assert s24.unique_visitors == 1
        assert s24.avg_active_seconds == 180
        assert s24.median_active_seconds == 180
        assert s24.nlq_live_queries == 1
        assert s24.nlq_cached_queries == 1
        assert s24.nlq_preset_runs == 1
        assert s24.nlq_limit_hits == 1
        assert s24.referrer_breakdown[0].label == "linkedin.com"
        assert s24.recent_visits[0].tabs_visited == ("log", "explore", "explore:ask")

        s7 = store.get_dashboard_summary("7d", now=base)
        assert s7.total_visits == 2
        assert s7.unique_visitors == 1  # same IP hash across two visits
        assert s7.median_active_seconds == round((180 + MAX_ACTIVE_SECONDS) / 2)
        assert len(s7.daily_series) == 2

        s_all = store.get_dashboard_summary("all", now=base)
        assert s_all.total_visits == 3
        assert s_all.unique_visitors == 2
        as_dict: dict[str, Any] = s_all.to_dict()
        assert as_dict["kpis"]["total_visits"] == 3
        assert any(r["label"] == "github.com" for r in as_dict["referrer_breakdown"])
    finally:
        store.close()


def test_telemetry_store_writes_are_fail_soft_on_backend_error() -> None:
    def broken_connector(_url: str, _token: str) -> Any:
        raise RuntimeError("simulated Turso outage")

    cfg = TelemetryConfig(
        url="libsql://broken.turso.io",
        auth_token="fake-token",
        local_db_path=None,
        hash_salt=b"salt",
    )
    store = TelemetryStore(cfg, turso_connector=broken_connector)
    assert store.record_visit("sid_1", client_ip="1.2.3.4", user_agent="Mozilla/5.0") is False
    assert store.record_beacon("sid_1", active_seconds=30, events=[("tab_view", "log")]) is False
    assert store.record_feature_action("sid_1", "catch_logged") is False
    assert (
        store.record_nlq_query("sid_1", question="Test?", outcome="error", latency_ms=10)
        is False
    )
