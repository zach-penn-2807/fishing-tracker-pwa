"""Headless unit tests for src/ui/offline_bridge.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.database.db import init_db, start_session
from src.ui import offline_bridge
from src.utils.offline_sync import (
    OFFLINE_CONTEXT_STORAGE_KEY,
    OFFLINE_QUEUE_STORAGE_KEY,
    FailedEventSummary,
    OfflineSyncReport,
    SyncedEventSummary,
)


def test_parse_raw_queue_payload_handles_none_empty_invalid_and_valid_json() -> None:
    assert offline_bridge.parse_raw_queue_payload(None) is None
    assert offline_bridge.parse_raw_queue_payload("") == []
    assert offline_bridge.parse_raw_queue_payload("not-json") == []
    assert offline_bridge.parse_raw_queue_payload('{"not": "a list"}') == []
    assert offline_bridge.parse_raw_queue_payload('[{"event_id": "e1"}]') == [{"event_id": "e1"}]


def test_process_offline_queue_payload_dedupes_signature_and_queues_only_clearable_ids() -> None:
    state: dict[str, Any] = {}
    calls: list[list[Any]] = []

    def fake_sync(events, *, db_path=None) -> OfflineSyncReport:
        calls.append(list(events))
        return OfflineSyncReport(
            total_received=2,
            synced=(
                SyncedEventSummary(
                    event_id="evt_ok",
                    event_type="catch",
                    label="Mirror (10000g, Left rod)",
                    timestamp="2026-12-14T20:00",
                    weather_enriched=True,
                ),
            ),
            failed=(
                FailedEventSummary(
                    event_id="evt_bad",
                    event_type="catch",
                    label="Mirror (0g, Left rod)",
                    reason="weight_grams must be greater than zero.",
                ),
            ),
            clearable_event_ids=("evt_ok",),
        )

    raw_payload = json.dumps([{"event_id": "evt_ok"}, {"event_id": "evt_bad"}])
    first = offline_bridge.process_offline_queue_payload(raw_payload, state, sync_fn=fake_sync)
    assert first is not None
    assert first.synced_count == 1
    assert first.failed_count == 1
    assert state[offline_bridge.OFFLINE_SYNC_REPORT_KEY] == first
    assert offline_bridge.pop_pending_clear_event_ids(state) == ["evt_ok"]

    # Same payload before browser finishes clearing must not re-run sync.
    second = offline_bridge.process_offline_queue_payload(raw_payload, state, sync_fn=fake_sync)
    assert second is None
    assert len(calls) == 1

    # Arming retry resets the signature guard and increments the probe nonce.
    next_nonce = offline_bridge.arm_retry_offline_sync(state)
    assert next_nonce == 1
    third = offline_bridge.process_offline_queue_payload(raw_payload, state, sync_fn=fake_sync)
    assert third is not None
    assert len(calls) == 2


def test_mirror_offline_context_skips_unchanged_and_demo_mode(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "mirror.db"
    init_db(db_path)
    start_session("Pit 2", "The Point", start_time="2026-12-14T18:00", db_path=db_path)

    emitted: list[str] = []
    monkeypatch.setattr(
        offline_bridge.components,
        "html",
        lambda body, **_kwargs: emitted.append(body),
    )

    state: dict[str, Any] = {}
    # Demo mode must emit nothing.
    assert (
        offline_bridge.mirror_offline_context(
            db_path=db_path, primary_unit="lb", is_demo_mode=True, session_state=state
        )
        is False
    )
    assert emitted == []

    # First online mirror writes snapshot to localStorage.
    assert (
        offline_bridge.mirror_offline_context(
            db_path=db_path, primary_unit="lb", is_demo_mode=False, session_state=state
        )
        is True
    )
    assert len(emitted) == 1
    assert OFFLINE_CONTEXT_STORAGE_KEY in emitted[0]
    assert "Pit 2" in emitted[0]

    # Second call with unchanged data skips emitting another iframe.
    assert (
        offline_bridge.mirror_offline_context(
            db_path=db_path, primary_unit="lb", is_demo_mode=False, session_state=state
        )
        is False
    )
    assert len(emitted) == 1

    # Changing display unit triggers a fresh mirror write.
    assert (
        offline_bridge.mirror_offline_context(
            db_path=db_path, primary_unit="kg", is_demo_mode=False, session_state=state
        )
        is True
    )
    assert len(emitted) == 2


def test_run_offline_auto_sync_is_completely_bypassed_in_demo_mode() -> None:
    called = False

    def fail_if_called(_key: str) -> str:
        nonlocal called
        called = True
        return "[]"

    state: dict[str, Any] = {}
    report = offline_bridge.run_offline_auto_sync(
        db_path=None,
        is_demo_mode=True,
        session_state=state,
        eval_fn=fail_if_called,
    )
    assert report is None
    assert called is False


def test_run_offline_auto_sync_triggers_rerun_and_flushes_clear_on_next_pass(monkeypatch) -> None:
    emitted: list[str] = []
    reruns: list[bool] = []
    monkeypatch.setattr(
        offline_bridge.components,
        "html",
        lambda body, **_kwargs: emitted.append(body),
    )

    state: dict[str, Any] = {}
    raw_queue = json.dumps([{"event_id": "evt_1", "type": "catch"}])

    def fake_sync(_events, *, db_path=None) -> OfflineSyncReport:
        return OfflineSyncReport(
            total_received=1,
            synced=(
                SyncedEventSummary(
                    event_id="evt_1",
                    event_type="catch",
                    label="Mirror (12000g, Left rod)",
                    timestamp="2026-12-14T20:00",
                ),
            ),
            clearable_event_ids=("evt_1",),
        )

    report = offline_bridge.run_offline_auto_sync(
        db_path=None,
        is_demo_mode=False,
        session_state=state,
        eval_fn=lambda _key: raw_queue,
        sync_fn=fake_sync,
        rerun_fn=lambda: reruns.append(True),
    )

    assert report is not None and report.synced_count == 1
    assert reruns == [True]
    # Clear script is deferred until the rerun pass so st.rerun() doesn't drop it.
    assert emitted == []

    # On the rerun pass, the deferred clear script flushes into browser localStorage.
    offline_bridge.run_offline_auto_sync(
        db_path=None,
        is_demo_mode=False,
        session_state=state,
        eval_fn=lambda _key: raw_queue,
        sync_fn=fake_sync,
        rerun_fn=lambda: reruns.append(True),
    )
    assert len(emitted) == 1
    assert OFFLINE_QUEUE_STORAGE_KEY in emitted[0]
    assert "evt_1" in emitted[0]


def test_demo_pending_queue_notice_html_starts_hidden_and_checks_queue_key() -> None:
    html = offline_bridge.build_demo_pending_queue_notice_html()
    assert "display:none" in html
    assert OFFLINE_QUEUE_STORAGE_KEY in html
    assert "Owner Access" in html