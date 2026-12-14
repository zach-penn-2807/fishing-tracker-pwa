"""PWA head-tag injection, Service Worker registration, and live connection banner helpers."""

from __future__ import annotations

import streamlit.components.v1 as components

MANIFEST_PATH = "/app/static/manifest.json"
APPLE_TOUCH_ICON_PATH = "/app/static/icon-180.png"
ROOT_SW_PATH = "/sw.js"
STATIC_SW_PATH = "/app/static/sw.js"
OFFLINE_NOTEBOOK_PATH = "/app/static/offline.html"
BANNER_HEIGHT_PX = 50


def _build_sw_registration_js() -> str:
    """Return JS registering the root Service Worker with a local-dev static fallback."""
    return f"""
        const parentWin = window.parent || window;
        if (parentWin.navigator && 'serviceWorker' in parentWin.navigator && !parentWin.__dadFishingSwInit) {{
            parentWin.__dadFishingSwInit = true;
            parentWin.navigator.serviceWorker
                .register('{ROOT_SW_PATH}', {{ scope: '/' }})
                .catch(function() {{
                    return parentWin.navigator.serviceWorker.register('{STATIC_SW_PATH}');
                }})
                .catch(function() {{
                    // Non-fatal if browser blocks Service Workers (e.g. private browsing).
                }});
        }}
    """


def build_pwa_head_html(*, enable_service_worker: bool = True) -> str:
    """Return the script snippet that injects PWA manifest, iOS tags, and optional SW registration."""
    sw_snippet = _build_sw_registration_js() if enable_service_worker else ""
    return f"""
        <script>
        const parentDoc = window.parent.document;
        if (!parentDoc.querySelector('link[rel="manifest"]')) {{
            const tags = [
                {{ tag: 'link', rel: 'manifest', href: '{MANIFEST_PATH}' }},
                {{ tag: 'link', rel: 'apple-touch-icon', sizes: '180x180', href: '{APPLE_TOUCH_ICON_PATH}' }},
                {{ tag: 'meta', name: 'apple-mobile-web-app-capable', content: 'yes' }},
                {{ tag: 'meta', name: 'apple-mobile-web-app-status-bar-style', content: 'default' }},
                {{ tag: 'meta', name: 'apple-mobile-web-app-title', content: 'Catch Log' }}
            ];
            tags.forEach(t => {{
                const el = parentDoc.createElement(t.tag);
                Object.entries(t).forEach(([k, v]) => {{ if (k !== 'tag') el.setAttribute(k, v); }});
                parentDoc.head.appendChild(el);
            }});
        }}
        {sw_snippet}
        </script>
        """


def build_connection_banner_html(*, allow_offline_notebook: bool = True) -> str:
    """Return the HTML/JS snippet for the live online/offline status banner.

    When allow_offline_notebook is True, losing signal turns the banner into a
    full-width, thumb-friendly button opening /app/static/offline.html (no forced redirect).
    """
    offline_action_js = (
        f"""
                box.style.background = '#FEF3C7';
                box.style.color = '#92400E';
                box.style.border = '1.5px solid #D97706';
                box.style.cursor = 'pointer';
                box.textContent = '⚠ Signal Lost — Open Offline Notebook →';
                box.onclick = function() {{
                    const targetWin = window.top || window.parent || window;
                    targetWin.location.href = '{OFFLINE_NOTEBOOK_PATH}';
                }};
        """
        if allow_offline_notebook
        else """
                box.style.background = '#FDECEC';
                box.style.color = '#B42318';
                box.style.border = '1px solid #F5B8B4';
                box.style.cursor = 'default';
                box.textContent = '⚠ Offline — Reconnect to continue';
                box.onclick = null;
        """
    )

    return f"""
        <button id="net-status" type="button"
             style="width:100%;font-family:-apple-system,BlinkMacSystemFont,sans-serif;
             font-size:13.5px;font-weight:700;padding:10px 12px;border-radius:10px;
             text-align:center;border:none;outline:none;"></button>
        <script>
        const box = document.getElementById('net-status');
        function updateStatus() {{
            if (navigator.onLine) {{
                box.style.background = '#E6EFEA';
                box.style.color = '#1B7F5C';
                box.style.border = '1px solid #C5DDD1';
                box.style.cursor = 'default';
                box.textContent = '● Connected — Ready to Log';
                box.onclick = null;
            }} else {{
                {offline_action_js}
            }}
        }}
        window.addEventListener('online', updateStatus);
        window.addEventListener('offline', updateStatus);
        updateStatus();
        </script>
        """


def inject_pwa_head(*, enable_service_worker: bool = True) -> None:
    """Inject PWA manifest, Apple Home Screen tags, and optional Service Worker registration."""
    components.html(
        build_pwa_head_html(enable_service_worker=enable_service_worker),
        height=0,
    )


def render_connection_banner(*, allow_offline_notebook: bool = True) -> None:
    """Render a live online/offline status banner with optional Offline Notebook jump button."""
    components.html(
        build_connection_banner_html(allow_offline_notebook=allow_offline_notebook),
        height=BANNER_HEIGHT_PX,
    )