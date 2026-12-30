"""Server-rendered Emerald Sonar HTML + inline SVG views for the Demo monitoring dashboard."""

from __future__ import annotations

import html
from collections.abc import Sequence

from src.telemetry.store import (
    VALID_RANGE_KEYS,
    BreakdownItem,
    DailyMetricPoint,
    SimpleBreakdownItem,
    TelemetryDashboardSummary,
    TelemetryRangeKey,
)

_TARGET_LABELS: dict[str, str] = {
    "log": "Log Tab",
    "sessions": "Sessions Tab",
    "explore": "Explore Tab",
    "conditions": "Conditions Tab",
    "more": "More Tab",
    "explore:ask": "Explore › Ask (AI)",
    "explore:stats": "Explore › Stats",
    "explore:compare": "Explore › Compare",
    "explore:filter": "Explore › Filter",
    "explore:gallery": "Explore › Gallery",
    "banner:sessions": "Banner › Sessions",
    "banner:explore": "Banner › Explore",
    "banner:conditions": "Banner › Conditions",
    "catch_logged": "Catch Logged",
    "session_started": "Session Started",
    "swim_switched": "Swim Switched",
    "photo_uploaded": "Photo Uploaded",
    "compare_run": "Compare Run",
    "conditions_viewed": "Conditions Viewed",
    "demo_reset": "Demo Reset",
    "demo_cleared": "Demo Cleared",
    "json_exported": "JSON Exported",
}

_OUTCOME_LABELS: dict[str, tuple[str, str]] = {
    "live_ok": ("LIVE", "badge-ok"),
    "cached_ok": ("CACHED", "badge-info"),
    "unsupported": ("UNSUPPORTED", "badge-warn"),
    "demo_limit_reached": ("SESSION CAP", "badge-warn"),
    "rate_limited": ("RATE LIMIT", "badge-err"),
    "error": ("ERROR", "badge-err"),
}

_BASE_CSS = """
:root {
  color-scheme: dark;
  --bg: #080f0d;
  --panel: #101c18;
  --panel-alt: #14241e;
  --border: #203830;
  --emerald: #34d399;
  --emerald-dim: #10b981;
  --cyan: #38bdf8;
  --amber: #fbbf24;
  --rose: #fb7185;
  --text: #e6f4ef;
  --muted: #8fb3a6;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
  background: radial-gradient(circle at top, #0f211b 0%, var(--bg) 55%);
  color: var(--text);
  min-height: 100dvh;
}
.shell { max-width: 1080px; margin: 0 auto; padding: 20px 16px 40px; }
.topbar {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 12px; padding-bottom: 16px; border-bottom: 1px solid var(--border); margin-bottom: 20px;
}
.brand { display: flex; flex-direction: column; gap: 2px; }
.brand h1 { margin: 0; font-size: 1.25rem; letter-spacing: 0.02em; color: var(--emerald); }
.brand span { font-size: 0.78rem; color: var(--muted); }
.controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.pill-group {
  display: inline-flex; background: var(--panel); border: 1px solid var(--border);
  border-radius: 8px; padding: 2px; gap: 2px;
}
.pill-link {
  color: var(--muted); text-decoration: none; font-size: 0.78rem; font-weight: 600;
  padding: 6px 10px; border-radius: 6px;
}
.pill-link.active { background: var(--emerald); color: #052e22; }
.btn {
  display: inline-flex; align-items: center; gap: 6px; text-decoration: none; cursor: pointer;
  background: var(--panel); color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 7px 12px; font-size: 0.78rem; font-weight: 600;
}
.btn-primary {
  background: var(--emerald); color: #052e22; border-color: var(--emerald);
  padding: 11px 18px; font-size: 0.92rem;
}
.email-tag {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.74rem; color: var(--muted); background: var(--panel);
  border: 1px solid var(--border); padding: 6px 9px; border-radius: 8px;
}
.kpi-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px; margin-bottom: 16px;
}
.card {
  background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 16px;
}
.card h2 {
  margin: 0 0 12px; font-size: 0.85rem; text-transform: uppercase;
  letter-spacing: 0.06em; color: var(--muted);
}
.kpi-label { font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }
.kpi-value {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 1.75rem; font-weight: 700; margin: 6px 0 4px; color: var(--text);
  font-variant-numeric: tabular-nums;
}
.kpi-sub { font-size: 0.76rem; color: var(--muted); }
.grid-2 {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 12px; margin-bottom: 16px;
}
.mb-16 { margin-bottom: 16px; }
.bar-list { display: flex; flex-direction: column; gap: 8px; }
.bar-row { display: flex; flex-direction: column; gap: 4px; }
.bar-meta { display: flex; justify-content: space-between; font-size: 0.8rem; gap: 8px; }
.bar-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar-count {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: var(--emerald);
  white-space: nowrap; font-variant-numeric: tabular-nums;
}
.bar-track { height: 7px; background: #0a1411; border-radius: 999px; overflow: hidden; }
.bar-fill { height: 100%; background: linear-gradient(90deg, var(--emerald-dim), var(--emerald)); border-radius: 999px; }
.bar-fill.cyan { background: linear-gradient(90deg, #0284c7, var(--cyan)); }
.badge {
  display: inline-block; padding: 2px 7px; border-radius: 999px;
  font-size: 0.68rem; font-weight: 700; letter-spacing: 0.04em;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
.badge-ok { background: rgba(52,211,153,0.16); color: var(--emerald); border: 1px solid rgba(52,211,153,0.35); }
.badge-info { background: rgba(56,189,248,0.16); color: var(--cyan); border: 1px solid rgba(56,189,248,0.35); }
.badge-warn { background: rgba(251,191,36,0.16); color: var(--amber); border: 1px solid rgba(251,191,36,0.35); }
.badge-err { background: rgba(251,113,133,0.16); color: var(--rose); border: 1px solid rgba(251,113,133,0.35); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
th, td {
  text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border);
  vertical-align: top;
}
th { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }
.empty { color: var(--muted); font-size: 0.82rem; margin: 4px 0; }
.chart-svg { width: 100%; height: 150px; display: block; }
.auth-wrap {
  min-height: 100dvh; display: flex; align-items: center; justify-content: center; padding: 20px;
}
.auth-card {
  width: 100%; max-width: 400px; background: var(--panel); border: 1px solid var(--border);
  border-radius: 14px; padding: 28px 24px; text-align: center;
}
.auth-card h1 { margin: 0 0 8px; color: var(--emerald); font-size: 1.35rem; }
.auth-card p { margin: 0 0 20px; color: var(--muted); font-size: 0.88rem; line-height: 1.45; }
.alert {
  background: rgba(251,113,133,0.12); border: 1px solid rgba(251,113,133,0.4);
  color: var(--rose); padding: 10px 12px; border-radius: 8px; font-size: 0.82rem;
  margin-bottom: 16px;
}
.footer { margin-top: 20px; text-align: center; font-size: 0.74rem; color: var(--muted); }
.inline-form { margin: 0; }
.outcome-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
"""


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _format_duration(seconds: int) -> str:
    sec = max(0, int(seconds))
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m {sec % 60:02d}s"
    return f"{sec // 3600}h {(sec % 3600) // 60:02d}m"


def _format_short_ts(iso_ts: str) -> str:
    cleaned = (iso_ts or "").replace("T", " ").replace("Z", "")
    return cleaned[:16] if len(cleaned) >= 16 else cleaned


def _friendly_target(target: str) -> str:
    if target in _TARGET_LABELS:
        return _TARGET_LABELS[target]
    if target.startswith("nlq_preset:"):
        preset_name = target.split(":", 1)[1].replace("_", " ").title()
        return f"Preset › {preset_name}"
    return target


def _page_shell(title: str, body_html: str) -> str:
    return (
        "<!doctype html>"
        '<html lang="en">'
        "<head>"
        '<meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        '<meta name="robots" content="noindex, nofollow" />'
        f"<title>{_esc(title)}</title>"
        f"<style>{_BASE_CSS}</style>"
        "</head>"
        f"<body>{body_html}</body>"
        "</html>"
    )


def render_login_page(*, error_message: str | None = None) -> str:
    """Render the OAuth 2.0 sign-in card."""
    alert = f'<div class="alert" role="alert">{_esc(error_message)}</div>' if error_message else ""
    body = (
        '<main class="auth-wrap">'
        '<section class="auth-card">'
        "<h1>Carp Radar Monitor</h1>"
        "<p>Private activity dashboard for the public Portfolio Demo. "
        "Sign in with your allowlisted Google account.</p>"
        f"{alert}"
        '<a class="btn btn-primary" href="/auth/google/start">Sign in with Google</a>'
        "</section>"
        "</main>"
    )
    return _page_shell("Sign In | Carp Radar Monitor", body)


def render_forbidden_page(*, email: str) -> str:
    """Render an access-denied card for verified Google accounts outside the allowlist."""
    body = (
        '<main class="auth-wrap">'
        '<section class="auth-card">'
        "<h1>Access Denied</h1>"
        f'<div class="alert">{_esc(email)} is not on the authorized allowlist.</div>'
        "<p>Switch to an authorized owner Google account to view Demo analytics.</p>"
        '<a class="btn btn-primary" href="/auth/google/start">Try another account</a>'
        "</section>"
        "</main>"
    )
    return _page_shell("Access Denied | Carp Radar Monitor", body)


def render_unconfigured_page(*, reason: str) -> str:
    """Render a fail-closed 503 configuration notice (never exposes secret values)."""
    body = (
        '<main class="auth-wrap">'
        '<section class="auth-card">'
        "<h1>Monitor Not Configured</h1>"
        f'<div class="alert">{_esc(reason)}</div>'
        "<p>Set the required Cloud Run environment variables to enable access.</p>"
        "</section>"
        "</main>"
    )
    return _page_shell("Setup Required | Carp Radar Monitor", body)


def _render_daily_svg(points: Sequence[DailyMetricPoint]) -> str:
    if not points:
        return '<p class="empty">No visits recorded in this time range yet.</p>'
    width = 680
    height = 148
    pad_left = 28
    pad_bottom = 26
    pad_top = 12
    chart_w = width - pad_left - 12
    chart_h = height - pad_top - pad_bottom
    max_visits = max(1, max(p.visits for p in points))
    step = chart_w / max(1, len(points))
    bar_w = max(6.0, min(42.0, step * 0.65))

    bars: list[str] = []
    for idx, point in enumerate(points):
        bar_h = (point.visits / max_visits) * chart_h
        x = pad_left + idx * step + (step - bar_w) / 2
        y = pad_top + (chart_h - bar_h)
        day_short = point.day[5:] if len(point.day) >= 10 else point.day
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(2.0, bar_h):.1f}" '
            f'rx="3" fill="#34d399"><title>{_esc(point.day)}: {point.visits} visits, '
            f'{point.unique_visitors} unique</title></rect>'
        )
        if len(points) <= 14 or idx in (0, len(points) - 1) or idx % max(1, len(points) // 7) == 0:
            label_x = x + bar_w / 2
            bars.append(
                f'<text x="{label_x:.1f}" y="{height - 7}" text-anchor="middle" '
                f'fill="#8fb3a6" font-size="10" font-family="ui-monospace, monospace">'
                f"{_esc(day_short)}</text>"
            )

    axis = (
        f'<line x1="{pad_left}" y1="{pad_top + chart_h}" x2="{width - 10}" '
        f'y2="{pad_top + chart_h}" stroke="#203830" stroke-width="1" />'
        f'<text x="{pad_left - 6}" y="{pad_top + 8}" text-anchor="end" '
        f'fill="#8fb3a6" font-size="10" font-family="ui-monospace, monospace">{max_visits}</text>'
        f'<text x="{pad_left - 6}" y="{pad_top + chart_h}" text-anchor="end" '
        f'fill="#8fb3a6" font-size="10" font-family="ui-monospace, monospace">0</text>'
    )
    return (
        f'<svg class="chart-svg" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="Daily demo visits bar chart">'
        f"{axis}{''.join(bars)}</svg>"
    )


def _render_breakdown_bars(
    items: Sequence[BreakdownItem],
    *,
    bar_class: str = "",
    empty_text: str = "No events recorded yet.",
) -> str:
    if not items:
        return f'<p class="empty">{_esc(empty_text)}</p>'
    max_count = max(1, max(item.count for item in items))
    rows: list[str] = []
    for item in items[:12]:
        pct = max(2, round((item.count / max_count) * 100))
        rows.append(
            '<div class="bar-row">'
            '<div class="bar-meta">'
            f'<span class="bar-name">{_esc(_friendly_target(item.target))}</span>'
            f'<span class="bar-count">{item.count} '
            f'<small style="color:#8fb3a6">({item.unique_visits}v)</small></span>'
            "</div>"
            '<div class="bar-track">'
            f'<div class="bar-fill {bar_class}" style="width:{pct}%"></div>'
            "</div>"
            "</div>"
        )
    return f'<div class="bar-list">{"".join(rows)}</div>'


def _render_simple_bars(
    items: Sequence[SimpleBreakdownItem],
    *,
    bar_class: str = "cyan",
    empty_text: str = "No data yet.",
) -> str:
    if not items:
        return f'<p class="empty">{_esc(empty_text)}</p>'
    max_v = max(1, max(item.visits for item in items))
    rows: list[str] = []
    for item in items:
        pct = max(2, round((item.visits / max_v) * 100))
        rows.append(
            '<div class="bar-row">'
            '<div class="bar-meta">'
            f'<span class="bar-name">{_esc(item.label)}</span>'
            f'<span class="bar-count">{item.visits}</span>'
            "</div>"
            '<div class="bar-track">'
            f'<div class="bar-fill {bar_class}" style="width:{pct}%"></div>'
            "</div>"
            "</div>"
        )
    return f'<div class="bar-list">{"".join(rows)}</div>'


def _render_range_pills(active_range: TelemetryRangeKey) -> str:
    labels = {"24h": "24h", "7d": "7d", "30d": "30d", "all": "All"}
    links = [
        f'<a class="pill-link{" active" if key == active_range else ""}" '
        f'href="/?range={_esc(key)}">{_esc(labels[key])}</a>'
        for key in VALID_RANGE_KEYS
    ]
    return f'<nav class="pill-group" aria-label="Time range">{"".join(links)}</nav>'


def render_dashboard_page(
    summary: TelemetryDashboardSummary,
    *,
    user_email: str,
) -> str:
    """Render the full Emerald Sonar monitoring dashboard HTML."""
    nlq_rows_html = ""
    if summary.recent_nlq_queries:
        trs = []
        for q in summary.recent_nlq_queries:
            label, cls = _OUTCOME_LABELS.get(q.outcome, (q.outcome.upper(), "badge-info"))
            trs.append(
                "<tr>"
                f'<td class="mono" style="white-space:nowrap">{_esc(_format_short_ts(q.occurred_at))}</td>'
                f"<td>{_esc(q.question)}</td>"
                f'<td><span class="badge {cls}">{_esc(label)}</span></td>'
                f'<td class="mono">{q.latency_ms} ms</td>'
                "</tr>"
            )
        nlq_rows_html = (
            '<div class="table-wrap"><table>'
            "<thead><tr><th>Time (UTC)</th><th>Question</th><th>Outcome</th><th>Latency</th></tr></thead>"
            f"<tbody>{''.join(trs)}</tbody></table></div>"
        )
    else:
        nlq_rows_html = '<p class="empty">No Gemini AI queries recorded in this range.</p>'

    visits_rows_html = ""
    if summary.recent_visits:
        trs = []
        for v in summary.recent_visits:
            tabs = ", ".join(_friendly_target(t).replace(" Tab", "") for t in v.tabs_visited) or "—"
            ai_label = f"{v.nlq_live_count} AI / {v.nlq_preset_count} pre"
            trs.append(
                "<tr>"
                f'<td class="mono" style="white-space:nowrap">{_esc(_format_short_ts(v.started_at))}</td>'
                f'<td class="mono">{_esc(_format_duration(v.active_seconds))}</td>'
                f"<td>{_esc(v.device_type)}</td>"
                f"<td>{_esc(v.referrer_domain)}</td>"
                f"<td>{_esc(tabs)}</td>"
                f'<td class="mono">{v.feature_count}</td>'
                f'<td class="mono" style="white-space:nowrap">{_esc(ai_label)}</td>'
                "</tr>"
            )
        visits_rows_html = (
            '<div class="table-wrap"><table>'
            "<thead><tr><th>Started (UTC)</th><th>Active Time</th><th>Device</th>"
            "<th>Referrer</th><th>Path</th><th>Actions</th><th>Gemini</th></tr></thead>"
            f"<tbody>{''.join(trs)}</tbody></table></div>"
        )
    else:
        visits_rows_html = '<p class="empty">No visits recorded in this range.</p>'

    body = (
        '<div class="shell">'
        '<header class="topbar">'
        '<div class="brand">'
        "<h1>Carp Radar Demo Monitor</h1>"
        "<span>Public Portfolio Demo telemetry • Zero Live fishing data</span>"
        "</div>"
        '<div class="controls">'
        f"{_render_range_pills(summary.range_key)}"
        f'<a class="btn" href="/?range={_esc(summary.range_key)}">Refresh</a>'
        f'<span class="email-tag">{_esc(user_email)}</span>'
        '<form class="inline-form" method="post" action="/auth/logout">'
        '<button type="submit" class="btn">Sign out</button>'
        "</form>"
        "</div>"
        "</header>"
        '<section class="kpi-grid">'
        '<div class="card"><div class="kpi-label">Total Visits</div>'
        f'<div class="kpi-value">{summary.total_visits}</div>'
        f'<div class="kpi-sub">{summary.total_events} total events</div></div>'
        '<div class="card"><div class="kpi-label">Est. Unique Visitors</div>'
        f'<div class="kpi-value">{summary.unique_visitors}</div>'
        '<div class="kpi-sub">Irreversible salted IP hash</div></div>'
        '<div class="card"><div class="kpi-label">Avg Time on Site</div>'
        f'<div class="kpi-value">{_esc(_format_duration(summary.avg_active_seconds))}</div>'
        f'<div class="kpi-sub">Median: {_esc(_format_duration(summary.median_active_seconds))}</div></div>'
        '<div class="card"><div class="kpi-label">Gemini Live Queries</div>'
        f'<div class="kpi-value">{summary.nlq_live_queries}</div>'
        f'<div class="kpi-sub">{summary.nlq_cached_queries} cached • '
        f'{summary.nlq_preset_runs} presets</div></div>'
        "</section>"
        '<section class="card mb-16">'
        "<h2>Daily Visits</h2>"
        f"{_render_daily_svg(summary.daily_series)}"
        "</section>"
        '<section class="grid-2">'
        '<div class="card"><h2>Where Visitors Went</h2>'
        f"{_render_breakdown_bars(summary.navigation_breakdown, empty_text='No tab events yet.')}</div>"
        '<div class="card"><h2>Features Used</h2>'
        f"{_render_breakdown_bars(summary.feature_breakdown, bar_class='cyan', empty_text='No feature actions yet.')}</div>"
        "</section>"
        '<section class="card mb-16">'
        "<h2>Gemini AI Activity</h2>"
        '<div class="outcome-pills">'
        f'<span class="badge badge-ok">LIVE: {summary.nlq_live_queries}</span>'
        f'<span class="badge badge-info">CACHED: {summary.nlq_cached_queries}</span>'
        f'<span class="badge badge-info">PRESETS: {summary.nlq_preset_runs}</span>'
        f'<span class="badge badge-warn">SESSION CAP: {summary.nlq_limit_hits}</span>'
        f'<span class="badge badge-err">RATE LIMIT: {summary.nlq_rate_limited}</span>'
        f'<span class="badge badge-err">ERRORS: {summary.nlq_errors}</span>'
        "</div>"
        f"{nlq_rows_html}"
        "</section>"
        '<section class="grid-2">'
        '<div class="card"><h2>Referrers</h2>'
        f"{_render_simple_bars(summary.referrer_breakdown, bar_class='cyan', empty_text='No referrers yet.')}</div>"
        '<div class="card"><h2>Devices</h2>'
        f"{_render_simple_bars(summary.device_breakdown, bar_class='', empty_text='No device data yet.')}</div>"
        "</section>"
        '<section class="card">'
        "<h2>Recent Visits</h2>"
        f"{visits_rows_html}"
        "</section>"
        f'<footer class="footer">Updated {_esc(_format_short_ts(summary.generated_at))} UTC '
        "• Bots &amp; ?notrack=1 visits excluded</footer>"
        "</div>"
    )
    return _page_shell("Carp Radar Demo Monitor", body)
