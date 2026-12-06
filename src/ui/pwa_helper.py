"""PWA head-tag injection and live online/offline connection banner helpers."""

from __future__ import annotations

import streamlit.components.v1 as components

MANIFEST_PATH = "/app/static/manifest.json"
APPLE_TOUCH_ICON_PATH = "/app/static/icon-180.png"


def build_pwa_head_html() -> str:
    """Return the script snippet that injects PWA manifest and Apple Home Screen tags."""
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
        </script>
        """


def build_connection_banner_html() -> str:
    """Return the HTML/JS snippet for the live online/offline status banner."""
    return """
        <div id="net-status" style="font-family:sans-serif;font-size:13px;font-weight:600;
             padding:6px 10px;border-radius:8px;text-align:center;"></div>
        <script>
        const box = document.getElementById('net-status');
        function updateStatus() {
            if (navigator.onLine) {
                box.style.background = '#E6EFEA';
                box.style.color = '#1B7F5C';
                box.textContent = '● Connected — Ready to Log';
            } else {
                box.style.background = '#FDECEC';
                box.style.color = '#B42318';
                box.textContent = '⚠ Offline — Keep screen open until signal returns to save';
            }
        }
        window.addEventListener('online', updateStatus);
        window.addEventListener('offline', updateStatus);
        updateStatus();
        </script>
        """


def inject_pwa_head() -> None:
    """Inject PWA manifest and Apple Home Screen metadata into the parent document head."""
    components.html(build_pwa_head_html(), height=0)


def render_connection_banner() -> None:
    """Render a live online/offline status banner so Dad knows if signal drops."""
    components.html(build_connection_banner_html(), height=38)