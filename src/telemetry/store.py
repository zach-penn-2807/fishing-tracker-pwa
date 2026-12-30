"""Privacy-preserving, fail-soft Demo telemetry store and dashboard aggregation queries."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from src.database.connection import LibSQLConnectionAdapter
from src.telemetry.config import TelemetryConfig
from src.telemetry.schema import TelemetryDBConnection, ensure_telemetry_schema

logger = logging.getLogger(__name__)

NO_TELEMETRY_COOKIE_NAME = "carp_radar_no_telemetry"
NO_TELEMETRY_HEADER_NAME = "x-telemetry-opt-out"
MAX_ACTIVE_SECONDS = 4 * 60 * 60  # 4 hours ceiling per visit
MAX_QUESTION_LEN = 200
MAX_EVENTS_PER_BEACON = 20
_NAV_EVENT_TYPES = ("tab_view", "subtab_view", "banner_quick_jump")
_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})

DeviceType = Literal["mobile", "tablet", "desktop", "unknown"]
TelemetryRangeKey = Literal["24h", "7d", "30d", "all"]
NLQOutcome = Literal[
    "live_ok",
    "cached_ok",
    "unsupported",
    "demo_limit_reached",
    "rate_limited",
    "error",
]
VALID_RANGE_KEYS: tuple[TelemetryRangeKey, ...] = ("24h", "7d", "30d", "all")

_RANGE_DELTAS: dict[TelemetryRangeKey, timedelta | None] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "all": None,
}

_BOT_UA_RE = re.compile(
    r"(?i)("
    r"googlehc|googlebot|bingbot|duckduckbot|baiduspider|yandexbot|slurp|applebot|"
    r"linkedinbot|slackbot|discordbot|twitterbot|facebookexternalhit|whatsapp|"
    r"telegrambot|redditbot|pinterest|embedly|quora|vkshare|meta-externalagent|"
    r"crawler|spider|headlesschrome|phantomjs|puppeteer|playwright|"
    r"curl/|wget/|python-requests|python-urllib|httpx/|aiohttp/|go-http-client|"
    r"uptimerobot|pingdom|statuscake|site24x7|datadog|newrelic|\bbot\b"
    r")"
)
_TABLET_UA_RE = re.compile(r"(?i)(ipad|tablet|kindle|silk|playbook|(?!.*mobile)android)")
_MOBILE_UA_RE = re.compile(r"(?i)(iphone|ipod|android.*mobile|windows phone|blackberry|mobi)")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE = re.compile(r"\s+")
_ALLOWED_LANDING_PATHS = frozenset({"/", "/sessions", "/explore", "/conditions", "/more"})

TursoConnector = Callable[[str, str], Any]


def _default_turso_connector(url: str, auth_token: str) -> Any:
    import libsql

    return libsql.connect(url, auth_token=auth_token)


def _utc_now(now: datetime | None = None) -> datetime:
    current = datetime.now(UTC) if now is None else now
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def _format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clamp_active_seconds(raw: int | float | None) -> int:
    if raw is None:
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(0, min(MAX_ACTIVE_SECONDS, value))


def _clamp_latency_ms(raw: int | float | None) -> int:
    if raw is None:
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(0, min(120_000, value))


def hash_visitor_ip(client_ip: str | None, salt: bytes) -> str:
    """Compute an irreversible 16-hex-char HMAC-SHA256 hash of a visitor IP (never stores raw IP)."""
    normalized = (client_ip or "unknown").strip().lower() or "unknown"
    digest = hmac.new(salt, normalized.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:16]


def is_bot_user_agent(user_agent: str | None) -> bool:
    """Return True if the User-Agent belongs to a healthchecker, crawler, link previewer, or CLI tool."""
    if not user_agent or not user_agent.strip():
        return False
    return bool(_BOT_UA_RE.search(user_agent))


def classify_device(user_agent: str | None) -> DeviceType:
    """Classify a browser User-Agent loosely into tablet, mobile, desktop, or unknown."""
    ua = (user_agent or "").strip()
    if not ua:
        return "unknown"
    if _TABLET_UA_RE.search(ua):
        return "tablet"
    if _MOBILE_UA_RE.search(ua):
        return "mobile"
    if any(token in ua.lower() for token in ("mozilla/", "chrome/", "safari/", "firefox/", "edg/")):
        return "desktop"
    return "unknown"


def _strip_host_port(raw_host: str) -> str:
    cleaned = raw_host.strip().lower()
    if not cleaned:
        return ""
    if cleaned.startswith("["):
        end = cleaned.find("]")
        return cleaned[1:end] if end != -1 else cleaned
    return cleaned.split(":", 1)[0].strip()


def extract_referrer_domain(
    raw_referrer: str | None,
    self_hosts: Iterable[str] = (),
) -> str:
    """Return lowercase hostname only (zero paths/queries) or 'direct' for empty/self referrers."""
    cleaned = (raw_referrer or "").strip()
    if not cleaned:
        return "direct"
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return "direct"
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return "direct"
    host = parsed.hostname.strip().lower()
    if host.startswith("www.") and len(host) > 4:
        host = host[4:]

    normalized_self = {_strip_host_port(h) for h in self_hosts if h and h.strip()}
    normalized_self = {h[4:] if h.startswith("www.") and len(h) > 4 else h for h in normalized_self}
    if host in normalized_self:
        return "direct"
    return host[:120]


def normalize_landing_path(raw_path: str | None) -> str:
    """Collapse any requested path to one of the known Demo SPA tab routes."""
    if not raw_path:
        return "/"
    cleaned = raw_path.split("?", 1)[0].split("#", 1)[0].strip().lower()
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"
    if len(cleaned) > 1 and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    if cleaned in _ALLOWED_LANDING_PATHS:
        return cleaned
    for allowed in ("/sessions", "/explore", "/conditions", "/more"):
        if cleaned.startswith(f"{allowed}/"):
            return allowed
    return "/"


def sanitize_nlq_question(question: str | None, max_len: int = MAX_QUESTION_LEN) -> str:
    """Strip control characters, collapse whitespace, and truncate a Gemini query safely."""
    if not question:
        return ""
    without_ctrl = _CONTROL_CHARS_RE.sub(" ", str(question))
    collapsed = _WHITESPACE_RE.sub(" ", without_ctrl).strip()
    if max_len > 0 and len(collapsed) > max_len:
        return f"{collapsed[: max(1, max_len - 1)].rstrip()}…"
    return collapsed


def is_telemetry_opted_out(
    cookies: Mapping[str, str],
    headers: Mapping[str, str],
) -> bool:
    """Return True if the browser opted out via cookie or explicit opt-out header."""
    cookie_val = (cookies.get(NO_TELEMETRY_COOKIE_NAME) or "").strip().lower()
    if cookie_val in _TRUTHY_VALUES:
        return True
    for key, val in headers.items():
        if key.lower() == NO_TELEMETRY_HEADER_NAME:
            return str(val).strip().lower() in _TRUTHY_VALUES
    return False


def _compute_median_int(values: Sequence[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return round((ordered[mid - 1] + ordered[mid]) / 2)


def _row_get(row: Any, key: str, idx: int) -> Any:
    if hasattr(row, "keys"):
        return row[key]
    return row[idx]


@dataclass(frozen=True)
class DailyMetricPoint:
    """Single UTC day rollup of Demo visits and dwell time."""

    day: str
    visits: int
    unique_visitors: int
    avg_active_seconds: int


@dataclass(frozen=True)
class BreakdownItem:
    """Aggregated event count and unique visit reach for a navigation/feature target."""

    target: str
    count: int
    unique_visits: int


@dataclass(frozen=True)
class SimpleBreakdownItem:
    """Simple visit count grouped by referrer domain or device type."""

    label: str
    visits: int


@dataclass(frozen=True)
class RecentNLQQuery:
    """Recent sanitized Gemini question entry for the dashboard log."""

    occurred_at: str
    question: str
    outcome: str
    from_cache: bool
    latency_ms: int


@dataclass(frozen=True)
class RecentVisit:
    """Summary row for one recent Demo visitor session."""

    session_id: str
    started_at: str
    last_seen_at: str
    active_seconds: int
    device_type: str
    referrer_domain: str
    tabs_visited: tuple[str, ...]
    feature_count: int
    nlq_live_count: int
    nlq_preset_count: int


@dataclass(frozen=True)
class TelemetryDashboardSummary:
    """Complete aggregated payload powering both HTML and JSON dashboard views."""

    range_key: TelemetryRangeKey
    generated_at: str
    total_visits: int
    unique_visitors: int
    avg_active_seconds: int
    median_active_seconds: int
    total_events: int
    nlq_live_queries: int
    nlq_cached_queries: int
    nlq_preset_runs: int
    nlq_limit_hits: int
    nlq_rate_limited: int
    nlq_errors: int
    daily_series: tuple[DailyMetricPoint, ...]
    navigation_breakdown: tuple[BreakdownItem, ...]
    feature_breakdown: tuple[BreakdownItem, ...]
    referrer_breakdown: tuple[SimpleBreakdownItem, ...]
    device_breakdown: tuple[SimpleBreakdownItem, ...]
    recent_nlq_queries: tuple[RecentNLQQuery, ...]
    recent_visits: tuple[RecentVisit, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the summary into plain JSON-compatible dictionaries."""
        return {
            "range_key": self.range_key,
            "generated_at": self.generated_at,
            "kpis": {
                "total_visits": self.total_visits,
                "unique_visitors": self.unique_visitors,
                "avg_active_seconds": self.avg_active_seconds,
                "median_active_seconds": self.median_active_seconds,
                "total_events": self.total_events,
                "nlq_live_queries": self.nlq_live_queries,
                "nlq_cached_queries": self.nlq_cached_queries,
                "nlq_preset_runs": self.nlq_preset_runs,
                "nlq_limit_hits": self.nlq_limit_hits,
                "nlq_rate_limited": self.nlq_rate_limited,
                "nlq_errors": self.nlq_errors,
            },
            "daily_series": [
                {
                    "day": p.day,
                    "visits": p.visits,
                    "unique_visitors": p.unique_visitors,
                    "avg_active_seconds": p.avg_active_seconds,
                }
                for p in self.daily_series
            ],
            "navigation_breakdown": [
                {
                    "target": item.target,
                    "count": item.count,
                    "unique_visits": item.unique_visits,
                }
                for item in self.navigation_breakdown
            ],
            "feature_breakdown": [
                {
                    "target": item.target,
                    "count": item.count,
                    "unique_visits": item.unique_visits,
                }
                for item in self.feature_breakdown
            ],
            "referrer_breakdown": [
                {"label": item.label, "visits": item.visits}
                for item in self.referrer_breakdown
            ],
            "device_breakdown": [
                {"label": item.label, "visits": item.visits}
                for item in self.device_breakdown
            ],
            "recent_nlq_queries": [
                {
                    "occurred_at": q.occurred_at,
                    "question": q.question,
                    "outcome": q.outcome,
                    "from_cache": q.from_cache,
                    "latency_ms": q.latency_ms,
                }
                for q in self.recent_nlq_queries
            ],
            "recent_visits": [
                {
                    "session_id": v.session_id,
                    "started_at": v.started_at,
                    "last_seen_at": v.last_seen_at,
                    "active_seconds": v.active_seconds,
                    "device_type": v.device_type,
                    "referrer_domain": v.referrer_domain,
                    "tabs_visited": list(v.tabs_visited),
                    "feature_count": v.feature_count,
                    "nlq_live_count": v.nlq_live_count,
                    "nlq_preset_count": v.nlq_preset_count,
                }
                for v in self.recent_visits
            ],
        }


class TelemetryStore:
    """Thread-safe, fail-soft write / read store backed by dedicated Turso or local SQLite."""

    def __init__(
        self,
        config: TelemetryConfig,
        *,
        turso_connector: TursoConnector | None = None,
    ) -> None:
        self._config = config
        self._turso_connector = turso_connector
        self._lock = threading.RLock()
        self._conn: TelemetryDBConnection | None = None
        self._schema_initialized = False

    @property
    def backend_label(self) -> str:
        """Return a safe, secret-free backend descriptor."""
        return self._config.backend_label

    @classmethod
    def from_local_sqlite(
        cls,
        db_path: Path | str = ":memory:",
        *,
        hash_salt: bytes = b"test-telemetry-salt",
    ) -> TelemetryStore:
        """Convenience factory for local SQLite dev/test telemetry stores."""
        cfg = TelemetryConfig(
            url=None,
            auth_token=None,
            local_db_path=Path(str(db_path)) if str(db_path) != ":memory:" else Path(":memory:"),
            hash_salt=hash_salt,
        )
        return cls(cfg)

    def _open_conn_unlocked(self) -> TelemetryDBConnection:
        if self._conn is not None:
            return self._conn

        if self._config.is_turso:
            assert self._config.url is not None and self._config.auth_token is not None
            connector = self._turso_connector or _default_turso_connector
            raw_conn = connector(self._config.url, self._config.auth_token)
            conn: TelemetryDBConnection = LibSQLConnectionAdapter(raw_conn)
            conn.execute("PRAGMA foreign_keys = ON;")
        else:
            target = self._config.local_db_path
            if target is None:
                raise RuntimeError("TelemetryConfig has neither Turso nor local_db_path set.")
            if str(target) != ":memory:":
                target.parent.mkdir(parents=True, exist_ok=True)
            sqlite_conn = sqlite3.connect(str(target), check_same_thread=False)
            sqlite_conn.row_factory = sqlite3.Row
            sqlite_conn.execute("PRAGMA foreign_keys = ON;")
            conn = sqlite_conn

        self._conn = conn
        if not self._schema_initialized:
            ensure_telemetry_schema(conn)
            self._schema_initialized = True
        return conn

    def _reset_conn_unlocked(self) -> None:
        conn = self._conn
        self._conn = None
        self._schema_initialized = False
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def close(self) -> None:
        """Close the cached database connection cleanly."""
        with self._lock:
            self._reset_conn_unlocked()

    def _ensure_visit_row_unlocked(
        self,
        conn: TelemetryDBConnection,
        *,
        session_id: str,
        client_ip: str | None,
        user_agent: str | None,
        now_iso: str,
        referrer_domain: str = "direct",
        landing_path: str = "/",
    ) -> None:
        visitor_hash = hash_visitor_ip(client_ip, self._config.hash_salt)
        device_type = classify_device(user_agent)
        clean_ref = (referrer_domain or "direct").strip().lower()[:120] or "direct"
        clean_path = normalize_landing_path(landing_path)

        existing = conn.execute(
            "SELECT referrer_domain, device_type FROM telemetry_visits WHERE session_id = ?;",
            (session_id,),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO telemetry_visits (
                    session_id, visitor_hash, started_at, last_seen_at,
                    active_seconds, device_type, referrer_domain, landing_path
                ) VALUES (?, ?, ?, ?, 0, ?, ?, ?);
                """,
                (session_id, visitor_hash, now_iso, now_iso, device_type, clean_ref, clean_path),
            )
            return

        stored_ref = str(_row_get(existing, "referrer_domain", 0) or "direct")
        stored_device = str(_row_get(existing, "device_type", 1) or "unknown")
        next_ref = clean_ref if stored_ref == "direct" and clean_ref != "direct" else stored_ref
        next_device = (
            device_type if stored_device == "unknown" and device_type != "unknown" else stored_device
        )
        conn.execute(
            """
            UPDATE telemetry_visits
            SET last_seen_at = ?, referrer_domain = ?, device_type = ?
            WHERE session_id = ?;
            """,
            (now_iso, next_ref, next_device, session_id),
        )

    def _safe_write(self, op_name: str, writer: Callable[[TelemetryDBConnection], None]) -> bool:
        with self._lock:
            try:
                conn = self._open_conn_unlocked()
                writer(conn)
                conn.commit()
                return True
            except Exception as exc:
                logger.warning("Demo telemetry write failed (%s): %s", op_name, exc)
                self._reset_conn_unlocked()
                return False

    def record_visit(
        self,
        session_id: str,
        *,
        client_ip: str | None = None,
        user_agent: str | None = None,
        referrer: str | None = None,
        landing_path: str | None = None,
        self_hosts: Iterable[str] = (),
        now: datetime | None = None,
    ) -> bool:
        """Create or touch a Demo visitor session record (fail-soft)."""
        clean_sid = (session_id or "").strip()
        if not clean_sid:
            return False
        now_iso = _format_utc_iso(_utc_now(now))
        ref_domain = extract_referrer_domain(referrer, self_hosts=self_hosts)

        def _write(conn: TelemetryDBConnection) -> None:
            self._ensure_visit_row_unlocked(
                conn,
                session_id=clean_sid,
                client_ip=client_ip,
                user_agent=user_agent,
                now_iso=now_iso,
                referrer_domain=ref_domain,
                landing_path=landing_path or "/",
            )

        return self._safe_write("record_visit", _write)

    def record_beacon(
        self,
        session_id: str,
        *,
        client_ip: str | None = None,
        user_agent: str | None = None,
        active_seconds: int = 0,
        events: Sequence[tuple[str, str]] = (),
        referrer: str | None = None,
        landing_path: str | None = None,
        self_hosts: Iterable[str] = (),
        now: datetime | None = None,
    ) -> bool:
        """Update visible dwell seconds idempotently and append allowlisted UI events (fail-soft)."""
        clean_sid = (session_id or "").strip()
        if not clean_sid:
            return False
        now_iso = _format_utc_iso(_utc_now(now))
        clamped_seconds = _clamp_active_seconds(active_seconds)
        ref_domain = extract_referrer_domain(referrer, self_hosts=self_hosts)
        bounded_events = list(events)[:MAX_EVENTS_PER_BEACON]

        def _write(conn: TelemetryDBConnection) -> None:
            self._ensure_visit_row_unlocked(
                conn,
                session_id=clean_sid,
                client_ip=client_ip,
                user_agent=user_agent,
                now_iso=now_iso,
                referrer_domain=ref_domain,
                landing_path=landing_path or "/",
            )
            conn.execute(
                """
                UPDATE telemetry_visits
                SET last_seen_at = ?,
                    active_seconds = CASE
                        WHEN active_seconds < ? THEN ?
                        ELSE active_seconds
                    END
                WHERE session_id = ?;
                """,
                (now_iso, clamped_seconds, clamped_seconds, clean_sid),
            )
            for event_type, target in bounded_events:
                conn.execute(
                    """
                    INSERT INTO telemetry_events (session_id, occurred_at, event_type, target, meta_json)
                    VALUES (?, ?, ?, ?, NULL);
                    """,
                    (clean_sid, now_iso, str(event_type)[:40], str(target)[:64]),
                )

        return self._safe_write("record_beacon", _write)

    def record_feature_action(
        self,
        session_id: str,
        target: str,
        *,
        client_ip: str | None = None,
        user_agent: str | None = None,
        meta: Mapping[str, Any] | None = None,
        is_nlq_preset: bool = False,
        now: datetime | None = None,
    ) -> bool:
        """Record a server-authoritative Demo feature action (fail-soft)."""
        clean_sid = (session_id or "").strip()
        clean_target = (target or "").strip()[:64]
        if not clean_sid or not clean_target:
            return False
        now_iso = _format_utc_iso(_utc_now(now))
        meta_json = json.dumps(dict(meta), separators=(",", ":"), sort_keys=True) if meta else None

        def _write(conn: TelemetryDBConnection) -> None:
            self._ensure_visit_row_unlocked(
                conn,
                session_id=clean_sid,
                client_ip=client_ip,
                user_agent=user_agent,
                now_iso=now_iso,
            )
            conn.execute(
                """
                INSERT INTO telemetry_events (session_id, occurred_at, event_type, target, meta_json)
                VALUES (?, ?, 'feature_action', ?, ?);
                """,
                (clean_sid, now_iso, clean_target, meta_json),
            )
            if is_nlq_preset:
                conn.execute(
                    """
                    UPDATE telemetry_visits
                    SET nlq_preset_count = nlq_preset_count + 1
                    WHERE session_id = ?;
                    """,
                    (clean_sid,),
                )

        return self._safe_write("record_feature_action", _write)

    def record_nlq_query(
        self,
        session_id: str,
        *,
        client_ip: str | None = None,
        user_agent: str | None = None,
        question: str,
        outcome: NLQOutcome,
        from_cache: bool = False,
        latency_ms: int = 0,
        now: datetime | None = None,
    ) -> bool:
        """Record a sanitized Gemini NLQ query attempt and outcome (fail-soft)."""
        clean_sid = (session_id or "").strip()
        if not clean_sid:
            return False
        now_iso = _format_utc_iso(_utc_now(now))
        clean_question = sanitize_nlq_question(question, max_len=MAX_QUESTION_LEN)
        cached_flag = 1 if from_cache else 0
        clamped_ms = _clamp_latency_ms(latency_ms)

        def _write(conn: TelemetryDBConnection) -> None:
            self._ensure_visit_row_unlocked(
                conn,
                session_id=clean_sid,
                client_ip=client_ip,
                user_agent=user_agent,
                now_iso=now_iso,
            )
            conn.execute(
                """
                INSERT INTO telemetry_nlq_logs (
                    session_id, occurred_at, question, outcome, from_cache, latency_ms
                ) VALUES (?, ?, ?, ?, ?, ?);
                """,
                (clean_sid, now_iso, clean_question, outcome, cached_flag, clamped_ms),
            )
            if from_cache or outcome == "cached_ok":
                conn.execute(
                    """
                    UPDATE telemetry_visits
                    SET nlq_cached_count = nlq_cached_count + 1
                    WHERE session_id = ?;
                    """,
                    (clean_sid,),
                )
            elif outcome in ("live_ok", "unsupported", "error"):
                conn.execute(
                    """
                    UPDATE telemetry_visits
                    SET nlq_live_count = nlq_live_count + 1
                    WHERE session_id = ?;
                    """,
                    (clean_sid,),
                )

        return self._safe_write("record_nlq_query", _write)

    def get_dashboard_summary(
        self,
        range_key: TelemetryRangeKey = "7d",
        *,
        now: datetime | None = None,
    ) -> TelemetryDashboardSummary:
        """Aggregate Demo telemetry KPIs, breakdowns, trends, and recent logs for a time window."""
        resolved_range: TelemetryRangeKey = (
            range_key if range_key in _RANGE_DELTAS else "7d"
        )
        now_dt = _utc_now(now)
        delta = _RANGE_DELTAS[resolved_range]
        cutoff_iso = _format_utc_iso(now_dt - delta) if delta is not None else None

        with self._lock:
            try:
                conn = self._open_conn_unlocked()
                return self._build_summary_unlocked(
                    conn,
                    range_key=resolved_range,
                    generated_at=_format_utc_iso(now_dt),
                    cutoff_iso=cutoff_iso,
                )
            except Exception:
                self._reset_conn_unlocked()
                raise

    def _build_summary_unlocked(
        self,
        conn: TelemetryDBConnection,
        *,
        range_key: TelemetryRangeKey,
        generated_at: str,
        cutoff_iso: str | None,
    ) -> TelemetryDashboardSummary:
        if cutoff_iso is not None:
            visit_rows = conn.execute(
                """
                SELECT session_id, visitor_hash, started_at, last_seen_at,
                       active_seconds, device_type, referrer_domain,
                       nlq_live_count, nlq_cached_count, nlq_preset_count
                FROM telemetry_visits
                WHERE started_at >= ?
                ORDER BY started_at DESC;
                """,
                (cutoff_iso,),
            ).fetchall()
            event_rows = conn.execute(
                """
                SELECT session_id, event_type, target
                FROM telemetry_events
                WHERE occurred_at >= ?;
                """,
                (cutoff_iso,),
            ).fetchall()
            nlq_rows = conn.execute(
                """
                SELECT occurred_at, question, outcome, from_cache, latency_ms
                FROM telemetry_nlq_logs
                WHERE occurred_at >= ?
                ORDER BY occurred_at DESC;
                """,
                (cutoff_iso,),
            ).fetchall()
        else:
            visit_rows = conn.execute(
                """
                SELECT session_id, visitor_hash, started_at, last_seen_at,
                       active_seconds, device_type, referrer_domain,
                       nlq_live_count, nlq_cached_count, nlq_preset_count
                FROM telemetry_visits
                ORDER BY started_at DESC;
                """
            ).fetchall()
            event_rows = conn.execute(
                "SELECT session_id, event_type, target FROM telemetry_events;"
            ).fetchall()
            nlq_rows = conn.execute(
                """
                SELECT occurred_at, question, outcome, from_cache, latency_ms
                FROM telemetry_nlq_logs
                ORDER BY occurred_at DESC;
                """
            ).fetchall()

        total_visits = len(visit_rows)
        unique_visitors_set: set[str] = set()
        active_durations: list[int] = []
        daily_buckets: dict[str, dict[str, Any]] = {}
        referrer_counts: dict[str, int] = defaultdict(int)
        device_counts: dict[str, int] = defaultdict(int)
        nlq_preset_runs = 0

        for row in visit_rows:
            v_hash = str(_row_get(row, "visitor_hash", 1))
            started_at = str(_row_get(row, "started_at", 2))
            active_sec = int(_row_get(row, "active_seconds", 4) or 0)
            device = str(_row_get(row, "device_type", 5) or "unknown")
            referrer = str(_row_get(row, "referrer_domain", 6) or "direct")
            preset_cnt = int(_row_get(row, "nlq_preset_count", 9) or 0)

            unique_visitors_set.add(v_hash)
            active_durations.append(active_sec)
            referrer_counts[referrer] += 1
            device_counts[device] += 1
            nlq_preset_runs += preset_cnt

            day_key = started_at[:10]
            bucket = daily_buckets.setdefault(
                day_key,
                {"visits": 0, "visitors": set(), "seconds_sum": 0},
            )
            bucket["visits"] += 1
            bucket["visitors"].add(v_hash)
            bucket["seconds_sum"] += active_sec

        avg_active_seconds = (
            round(sum(active_durations) / total_visits) if total_visits > 0 else 0
        )
        median_active_seconds = _compute_median_int(active_durations)

        daily_series = tuple(
            DailyMetricPoint(
                day=day_key,
                visits=int(bucket["visits"]),
                unique_visitors=len(bucket["visitors"]),
                avg_active_seconds=(
                    round(bucket["seconds_sum"] / bucket["visits"])
                    if bucket["visits"] > 0
                    else 0
                ),
            )
            for day_key, bucket in sorted(daily_buckets.items())
        )

        nav_counts: dict[str, int] = defaultdict(int)
        nav_sessions: dict[str, set[str]] = defaultdict(set)
        feat_counts: dict[str, int] = defaultdict(int)
        feat_sessions: dict[str, set[str]] = defaultdict(set)
        session_tabs: dict[str, list[str]] = defaultdict(list)
        session_feat_count: dict[str, int] = defaultdict(int)

        for row in event_rows:
            sid = str(_row_get(row, "session_id", 0))
            ev_type = str(_row_get(row, "event_type", 1))
            target = str(_row_get(row, "target", 2))
            if ev_type in _NAV_EVENT_TYPES:
                nav_counts[target] += 1
                nav_sessions[target].add(sid)
                if ev_type in ("tab_view", "subtab_view") and target not in session_tabs[sid]:
                    session_tabs[sid].append(target)
            else:
                feat_counts[target] += 1
                feat_sessions[target].add(sid)
                session_feat_count[sid] += 1

        navigation_breakdown = tuple(
            BreakdownItem(
                target=target,
                count=count,
                unique_visits=len(nav_sessions[target]),
            )
            for target, count in sorted(
                nav_counts.items(), key=lambda item: (-item[1], item[0])
            )
        )
        feature_breakdown = tuple(
            BreakdownItem(
                target=target,
                count=count,
                unique_visits=len(feat_sessions[target]),
            )
            for target, count in sorted(
                feat_counts.items(), key=lambda item: (-item[1], item[0])
            )
        )
        referrer_breakdown = tuple(
            SimpleBreakdownItem(label=label, visits=visits)
            for label, visits in sorted(
                referrer_counts.items(), key=lambda item: (-item[1], item[0])
            )[:12]
        )
        device_breakdown = tuple(
            SimpleBreakdownItem(label=label, visits=visits)
            for label, visits in sorted(
                device_counts.items(), key=lambda item: (-item[1], item[0])
            )
        )

        nlq_live_queries = 0
        nlq_cached_queries = 0
        nlq_limit_hits = 0
        nlq_rate_limited = 0
        nlq_errors = 0
        recent_nlq_list: list[RecentNLQQuery] = []

        for row in nlq_rows:
            occurred_at = str(_row_get(row, "occurred_at", 0))
            question = str(_row_get(row, "question", 1))
            outcome = str(_row_get(row, "outcome", 2))
            from_cache = bool(_row_get(row, "from_cache", 3))
            latency_ms = int(_row_get(row, "latency_ms", 4) or 0)

            if outcome == "cached_ok" or from_cache:
                nlq_cached_queries += 1
            elif outcome == "demo_limit_reached":
                nlq_limit_hits += 1
            elif outcome == "rate_limited":
                nlq_rate_limited += 1
            elif outcome == "error":
                nlq_errors += 1
                nlq_live_queries += 1
            elif outcome in ("live_ok", "unsupported"):
                nlq_live_queries += 1

            if len(recent_nlq_list) < 30:
                recent_nlq_list.append(
                    RecentNLQQuery(
                        occurred_at=occurred_at,
                        question=question,
                        outcome=outcome,
                        from_cache=from_cache,
                        latency_ms=latency_ms,
                    )
                )

        recent_visits_list: list[RecentVisit] = []
        for row in visit_rows[:25]:
            sid = str(_row_get(row, "session_id", 0))
            recent_visits_list.append(
                RecentVisit(
                    session_id=sid,
                    started_at=str(_row_get(row, "started_at", 2)),
                    last_seen_at=str(_row_get(row, "last_seen_at", 3)),
                    active_seconds=int(_row_get(row, "active_seconds", 4) or 0),
                    device_type=str(_row_get(row, "device_type", 5) or "unknown"),
                    referrer_domain=str(_row_get(row, "referrer_domain", 6) or "direct"),
                    tabs_visited=tuple(session_tabs.get(sid, ())),
                    feature_count=int(session_feat_count.get(sid, 0)),
                    nlq_live_count=int(_row_get(row, "nlq_live_count", 7) or 0),
                    nlq_preset_count=int(_row_get(row, "nlq_preset_count", 9) or 0),
                )
            )

        return TelemetryDashboardSummary(
            range_key=range_key,
            generated_at=generated_at,
            total_visits=total_visits,
            unique_visitors=len(unique_visitors_set),
            avg_active_seconds=avg_active_seconds,
            median_active_seconds=median_active_seconds,
            total_events=len(event_rows),
            nlq_live_queries=nlq_live_queries,
            nlq_cached_queries=nlq_cached_queries,
            nlq_preset_runs=nlq_preset_runs,
            nlq_limit_hits=nlq_limit_hits,
            nlq_rate_limited=nlq_rate_limited,
            nlq_errors=nlq_errors,
            daily_series=daily_series,
            navigation_breakdown=navigation_breakdown,
            feature_breakdown=feature_breakdown,
            referrer_breakdown=referrer_breakdown,
            device_breakdown=device_breakdown,
            recent_nlq_queries=tuple(recent_nlq_list),
            recent_visits=tuple(recent_visits_list),
        )
