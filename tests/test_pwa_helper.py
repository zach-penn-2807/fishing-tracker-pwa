"""Headless unit tests for src/ui/pwa_helper.py single-responsibility helpers."""

from __future__ import annotations

from src.ui import pwa_helper


def test_build_pwa_head_html_uses_180px_png_registers_sw_and_excludes_banner() -> None:
    html = pwa_helper.build_pwa_head_html()

    assert "/app/static/manifest.json" in html
    assert "/app/static/icon-180.png" in html
    assert "apple-touch-icon" in html
    assert "icon.svg" not in html
    assert "net-status" not in html
    assert "serviceWorker" in html
    assert "'/sw.js'" in html
    assert "'/app/static/sw.js'" in html


def test_build_pwa_head_html_skips_service_worker_in_demo_mode() -> None:
    html = pwa_helper.build_pwa_head_html(enable_service_worker=False)

    assert "/app/static/manifest.json" in html
    assert "/app/static/icon-180.png" in html
    assert "serviceWorker" not in html
    assert "/sw.js" not in html


def test_build_connection_banner_html_includes_offline_notebook_button_by_default() -> None:
    html = pwa_helper.build_connection_banner_html()

    assert 'id="net-status"' in html
    assert "navigator.onLine" in html
    assert "/app/static/offline.html" in html
    assert "Open Offline Notebook" in html
    assert 'rel="manifest"' not in html
    assert "apple-touch-icon" not in html


def test_build_connection_banner_html_hides_offline_notebook_in_demo_mode() -> None:
    html = pwa_helper.build_connection_banner_html(allow_offline_notebook=False)

    assert 'id="net-status"' in html
    assert "/app/static/offline.html" not in html
    assert "Open Offline Notebook" not in html


def test_inject_pwa_head_and_render_connection_banner_are_separate_calls(monkeypatch) -> None:
    calls: list[tuple[str, int | None]] = []

    def fake_html(body: str, height: int | None = None, **_kwargs) -> None:
        calls.append((body, height))

    monkeypatch.setattr(pwa_helper.components, "html", fake_html)

    pwa_helper.inject_pwa_head()
    assert len(calls) == 1
    assert calls[0][1] == 0
    assert "/app/static/icon-180.png" in calls[0][0]
    assert "net-status" not in calls[0][0]

    pwa_helper.render_connection_banner()
    assert len(calls) == 2
    assert calls[1][1] == pwa_helper.BANNER_HEIGHT_PX
    assert 'id="net-status"' in calls[1][0]
    assert "apple-touch-icon" not in calls[1][0]