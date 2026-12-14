"""Headless contract tests for static/sw.js and static/offline.html."""

from __future__ import annotations

import re
from pathlib import Path

from src.utils.offline_sync import (
    OFFLINE_CONTEXT_STORAGE_KEY,
    OFFLINE_QUEUE_STORAGE_KEY,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SW_PATH = REPO_ROOT / "static" / "sw.js"
OFFLINE_HTML_PATH = REPO_ROOT / "static" / "offline.html"


def test_service_worker_precaches_core_assets_and_bypasses_stcore() -> None:
    assert SW_PATH.exists(), "static/sw.js must exist"
    content = SW_PATH.read_text(encoding="utf-8")

    for required_asset in (
        "/app/static/offline.html",
        "/app/static/manifest.json",
        "/app/static/icon-180.png",
        "/app/static/icon-192.png",
        "/app/static/icon-512.png",
    ):
        assert required_asset in content

    assert 'request.mode === "navigate"' in content
    assert "/_stcore/" in content
    assert "skipWaiting" in content
    assert "clients.claim" in content


def test_offline_html_matches_sync_contract_and_is_self_contained() -> None:
    assert OFFLINE_HTML_PATH.exists(), "static/offline.html must exist"
    html = OFFLINE_HTML_PATH.read_text(encoding="utf-8")

    # Zero external CDN scripts or stylesheets so Airplane Mode loads 100% locally.
    assert not re.search(r'<script[^>]+src=["\']https?://', html, re.IGNORECASE)
    assert not re.search(r'<link[^>]+href=["\']https?://', html, re.IGNORECASE)

    # Clear offline indicator and exact shared localStorage keys.
    assert "OFFLINE MODE" in html
    assert OFFLINE_QUEUE_STORAGE_KEY in html
    assert OFFLINE_CONTEXT_STORAGE_KEY in html

    # All required v2.1 offline event types and bankside fields.
    for token in (
        "start_session",
        "switch_swim",
        "end_session",
        "carp_type",
        "weight_grams",
        "rod",
        "bait",
        "rig",
        "caught_at",
        "notes",
        "Mirror",
        "Common",
        "Left",
        "Middle",
        "Right",
        "UK lb / oz",
        "Kilograms (kg)",
    ):
        assert token in html