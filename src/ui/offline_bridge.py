"""Browser localStorage mirroring, auto-sync bridge, and confirmation banner helpers."""

from __future__ import annotations

import json
from collections.abc import Callable, MutableMapping, Sequence
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from src.utils.offline_sync import (
    OFFLINE_CONTEXT_STORAGE_KEY,
    OFFLINE_QUEUE_STORAGE_KEY,
    OfflineSyncReport,
    build_offline_context_snapshot,
    sync_offline_queue,
)

OFFLINE_SYNC_REPORT_KEY = "offline_sync_last_report"
OFFLINE_PENDING_CLEAR_IDS_KEY = "offline_pending_clear_event_ids"
OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY = "offline_sync_last_payload_sig"
OFFLINE_SYNC_NONCE_KEY = "offline_sync_probe_nonce"
OFFLINE_LAST_MIRRORED_CONTEXT_KEY = "offline_last_mirrored_context_json"

OFFLINE_BRIDGE_TRANSIENT_KEYS: tuple[str, ...] = (
    OFFLINE_SYNC_REPORT_KEY,
    OFFLINE_PENDING_CLEAR_IDS_KEY,
    OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY,
    OFFLINE_LAST_MIRRORED_CONTEXT_KEY,
)


def build_queue_read_js() -> str:
    """Return a JS expression for streamlit_js_eval reading the raw offline queue JSON."""
    key_js = json.dumps(OFFLINE_QUEUE_STORAGE_KEY)
    return (
        "(() => { try { "
        "const store = (window.parent && window.parent.localStorage) "
        "? window.parent.localStorage : window.localStorage; "
        f"return store.getItem({key_js}) || '[]'; "
        "} catch (e) { return '[]'; } })()"
    )


def build_mirror_context_html(snapshot: dict[str, Any]) -> str:
    """Build a zero-height script writing the read-only online snapshot into localStorage."""
    key_js = json.dumps(OFFLINE_CONTEXT_STORAGE_KEY)
    payload_js = json.dumps(json.dumps(snapshot, separators=(",", ":")))
    return f"""
<script>
(function() {{
  try {{
    var store = (window.parent && window.parent.localStorage) ? window.parent.localStorage : window.localStorage;
    store.setItem({key_js}, {payload_js});
  }} catch (err) {{
    // Non-fatal if browser restricts storage access.
  }}
}})();
</script>
""".strip()


def build_clear_queue_events_html(event_ids: Sequence[str]) -> str:
    """Build a zero-height script removing only verified event_ids from localStorage."""
    cleaned_ids = [str(eid).strip() for eid in event_ids if str(eid).strip()]
    key_js = json.dumps(OFFLINE_QUEUE_STORAGE_KEY)
    ids_js = json.dumps(cleaned_ids)
    return f"""
<script>
(function() {{
  try {{
    var store = (window.parent && window.parent.localStorage) ? window.parent.localStorage : window.localStorage;
    var raw = store.getItem({key_js});
    if (!raw) return;
    var parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return;
    var removeSet = new Set({ids_js});
    var remaining = parsed.filter(function(item) {{
      return !(item && typeof item === "object" && removeSet.has(String(item.event_id || "")));
    }});
    store.setItem({key_js}, JSON.stringify(remaining));
  }} catch (err) {{
    // Non-fatal fallback; 4-field duplicate guard protects against re-sync.
  }}
}})();
</script>
""".strip()


def build_demo_pending_queue_notice_html() -> str:
    """Build a client-side Dev Tools notice shown ONLY if localStorage has queued offline items."""
    key_js = json.dumps(OFFLINE_QUEUE_STORAGE_KEY)
    return f"""
<div id="demo-offline-notice" style="display:none;font-family:-apple-system,BlinkMacSystemFont,sans-serif;
     background:#FEF3C7;color:#92400E;border:1px solid #D97706;border-radius:8px;
     padding:8px 12px;font-size:13px;font-weight:600;"></div>
<script>
(function() {{
  try {{
    var store = (window.parent && window.parent.localStorage) ? window.parent.localStorage : window.localStorage;
    var raw = store.getItem({key_js});
    var parsed = raw ? JSON.parse(raw) : [];
    if (Array.isArray(parsed) && parsed.length > 0) {{
      var el = document.getElementById("demo-offline-notice");
      var noun = parsed.length === 1 ? "entry" : "entries";
      el.textContent = "⏳ " + parsed.length + " offline bankside " + noun +
        " waiting on this device — unlock Owner Access below to auto-sync.";
      el.style.display = "block";
    }}
  }} catch (err) {{
    // Stay hidden if storage is unavailable.
  }}
}})();
</script>
""".strip()


def parse_raw_queue_payload(raw_value: Any) -> list[Any] | None:
    """Parse raw streamlit_js_eval output into a queue list, or None if not yet evaluated."""
    if raw_value is None:
        return None
    if isinstance(raw_value, list):
        return raw_value
    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            return []
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def queue_clear_offline_events(
    session_state: MutableMapping[str, Any],
    event_ids: Sequence[str],
) -> None:
    """Queue verified event_ids to be removed from browser localStorage on next render."""
    cleaned = [str(eid).strip() for eid in event_ids if str(eid).strip()]
    if not cleaned:
        return
    existing = list(session_state.get(OFFLINE_PENDING_CLEAR_IDS_KEY) or [])
    merged = list(dict.fromkeys([*existing, *cleaned]))
    session_state[OFFLINE_PENDING_CLEAR_IDS_KEY] = merged


def pop_pending_clear_event_ids(
    session_state: MutableMapping[str, Any],
) -> list[str]:
    """Pop and return any queued event_ids awaiting browser localStorage removal."""
    raw = session_state.pop(OFFLINE_PENDING_CLEAR_IDS_KEY, None)
    if not isinstance(raw, list):
        return []
    return [str(eid).strip() for eid in raw if str(eid).strip()]


def should_mirror_context(
    snapshot: dict[str, Any],
    session_state: MutableMapping[str, Any],
) -> tuple[bool, str]:
    """Return (changed, signature) comparing snapshot content while ignoring updated_at."""
    comparable = {k: v for k, v in snapshot.items() if k != "updated_at"}
    signature = json.dumps(comparable, sort_keys=True, separators=(",", ":"))
    if session_state.get(OFFLINE_LAST_MIRRORED_CONTEXT_KEY) == signature:
        return False, signature
    return True, signature


def process_offline_queue_payload(
    raw_value: Any,
    session_state: MutableMapping[str, Any],
    *,
    db_path: Path | str | None = None,
    sync_fn: Callable[..., OfflineSyncReport] = sync_offline_queue,
) -> OfflineSyncReport | None:
    """Validate and sync a raw browser queue payload once per distinct queue signature."""
    events = parse_raw_queue_payload(raw_value)
    if not events:
        return None

    signature = json.dumps(events, sort_keys=True, default=str, separators=(",", ":"))
    if session_state.get(OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY) == signature:
        return None

    report = sync_fn(events, db_path=db_path)
    session_state[OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY] = signature
    session_state[OFFLINE_SYNC_REPORT_KEY] = report

    if report.clearable_event_ids:
        queue_clear_offline_events(session_state, report.clearable_event_ids)

    return report


def arm_retry_offline_sync(session_state: MutableMapping[str, Any]) -> int:
    """Reset the processed-payload guard and bump the probe nonce to retry failed entries."""
    session_state.pop(OFFLINE_SYNC_LAST_PAYLOAD_SIG_KEY, None)
    next_nonce = int(session_state.get(OFFLINE_SYNC_NONCE_KEY, 0)) + 1
    session_state[OFFLINE_SYNC_NONCE_KEY] = next_nonce
    return next_nonce


def dismiss_offline_sync_report(session_state: MutableMapping[str, Any]) -> None:
    """Clear the stored offline sync confirmation banner from session_state."""
    session_state.pop(OFFLINE_SYNC_REPORT_KEY, None)


def _eval_browser_queue(probe_key: str) -> Any:
    """Read browser localStorage queue via streamlit-js-eval (isolated for easy mocking)."""
    from streamlit_js_eval import streamlit_js_eval

    return streamlit_js_eval(js_expressions=build_queue_read_js(), key=probe_key)


def flush_pending_offline_clear(
    session_state: MutableMapping[str, Any] | None = None,
) -> bool:
    """Emit any pending localStorage removal script. Returns True if a script was emitted."""
    state = st.session_state if session_state is None else session_state
    ids = pop_pending_clear_event_ids(state)
    if not ids:
        return False
    components.html(build_clear_queue_events_html(ids), height=0, width=0)
    return True


def mirror_offline_context(
    *,
    db_path: Path | str | None,
    primary_unit: str,
    is_demo_mode: bool = False,
    session_state: MutableMapping[str, Any] | None = None,
) -> bool:
    """Mirror active session & tackle options to localStorage when online (skipped in Demo Mode)."""
    if is_demo_mode:
        return False
    state = st.session_state if session_state is None else session_state
    snapshot = build_offline_context_snapshot(db_path=db_path, primary_unit=primary_unit)
    changed, signature = should_mirror_context(snapshot, state)
    if not changed:
        return False
    components.html(build_mirror_context_html(snapshot), height=0, width=0)
    state[OFFLINE_LAST_MIRRORED_CONTEXT_KEY] = signature
    return True


def run_offline_auto_sync(
    *,
    db_path: Path | str | None,
    is_demo_mode: bool = False,
    session_state: MutableMapping[str, Any] | None = None,
    eval_fn: Callable[[str], Any] = _eval_browser_queue,
    sync_fn: Callable[..., OfflineSyncReport] = sync_offline_queue,
    rerun_fn: Callable[[], None] | None = None,
) -> OfflineSyncReport | None:
    """Probe browser localStorage on startup/reconnect and auto-sync pending entries.

    Completely bypassed in Public Demo Mode (zero streamlit_js_eval calls or reruns).
    """
    if is_demo_mode:
        return None

    state = st.session_state if session_state is None else session_state
    flush_pending_offline_clear(state)

    nonce = int(state.get(OFFLINE_SYNC_NONCE_KEY, 0))
    raw_value = eval_fn(f"offline_queue_probe_{nonce}")
    report = process_offline_queue_payload(
        raw_value,
        state,
        db_path=db_path,
        sync_fn=sync_fn,
    )
    if report is not None:
        if report.synced_count > 0:
            trigger_rerun = st.rerun if rerun_fn is None else rerun_fn
            trigger_rerun()
        else:
            flush_pending_offline_clear(state)
    return report


def render_offline_sync_banner(
    session_state: MutableMapping[str, Any] | None = None,
) -> None:
    """Render a confirmation banner listing synced items, skipped duplicates, and retry controls."""
    state = st.session_state if session_state is None else session_state
    report = state.get(OFFLINE_SYNC_REPORT_KEY)
    if not isinstance(report, OfflineSyncReport) or not report.has_activity:
        return

    lines: list[str] = []
    if report.synced_count:
        lines.append(f"**Synced {report.synced_count} offline item(s):**")
        for item in report.synced:
            weather_tag = " (weather enriched)" if item.weather_enriched else ""
            lines.append(f"- {item.label} at `{item.timestamp}`{weather_tag}")

    if report.duplicate_count:
        lines.append(
            f"**Skipped {report.duplicate_count} duplicate(s)** already in your logbook."
        )

    if report.failed_count:
        lines.append(f"**{report.failed_count} item(s) still need retry:**")
        for err in report.failed:
            lines.append(f"- {err.label}: {err.reason}")

    body = "\n".join(lines)
    if report.failed_count > 0:
        st.warning(body, icon="⚠️")
    else:
        st.success(body, icon="✅")

    col_retry, col_dismiss = st.columns(2)
    with col_retry:
        if report.failed_count > 0 and st.button(
            "Retry Failed Entries",
            key="offline_sync_retry_btn",
            use_container_width=True,
        ):
            arm_retry_offline_sync(state)
            st.rerun()
    with col_dismiss:
        if st.button(
            "Dismiss Sync Notice",
            key="offline_sync_dismiss_btn",
            use_container_width=True,
        ):
            dismiss_offline_sync_report(state)
            st.rerun()


def render_demo_pending_queue_notice() -> None:
    """Render the hidden-unless-needed client-side pending queue reminder inside Dev Tools."""
    components.html(build_demo_pending_queue_notice_html(), height=48)