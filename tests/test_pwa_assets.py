"""Headless tests for PWA static PNG icons and web app manifest."""

from __future__ import annotations

import json
import struct
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_PUBLIC_DIR = REPO_ROOT / "frontend" / "public"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == PNG_SIGNATURE, f"{path.name} is not a valid PNG file"
    assert raw[12:16] == b"IHDR", f"{path.name} missing IHDR chunk"
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


def test_required_pwa_png_icons_exist_with_exact_dimensions() -> None:
    expected_icons = {
        "apple-touch-icon.png": (180, 180),
        "icons/icon-192.png": (192, 192),
        "icons/icon-512.png": (512, 512),
        "icons/icon-maskable-512.png": (512, 512),
    }
    for rel_path, expected_dims in expected_icons.items():
        icon_path = FRONTEND_PUBLIC_DIR / rel_path
        assert icon_path.is_file(), f"Missing {icon_path}"
        assert _read_png_dimensions(icon_path) == expected_dims


def test_manifest_references_valid_png_icons_only() -> None:
    manifest_path = FRONTEND_PUBLIC_DIR / "manifest.webmanifest"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest.get("short_name") == "Carp Radar"
    assert manifest.get("theme_color") == "#030A07"
    assert manifest.get("background_color") == "#050F0B"

    icons = manifest.get("icons", [])
    assert len(icons) >= 2

    declared_sizes: set[str] = set()
    for icon in icons:
        src = icon["src"]
        assert src.startswith("/icons/")
        assert src.endswith(".png")
        assert "icon.svg" not in src
        assert icon["type"] == "image/png"

        rel_filename = src.lstrip("/")
        icon_file = FRONTEND_PUBLIC_DIR / rel_filename
        assert icon_file.is_file(), f"Manifest icon missing on disk: {icon_file}"

        width, height = _read_png_dimensions(icon_file)
        assert icon["sizes"] == f"{width}x{height}"
        declared_sizes.add(icon["sizes"])

    assert "192x192" in declared_sizes
    assert "512x512" in declared_sizes


def test_og_preview_png_exists_with_exact_dimensions() -> None:
    og_path = FRONTEND_PUBLIC_DIR / "og-preview.png"
    assert og_path.is_file(), f"Missing {og_path}"
    assert _read_png_dimensions(og_path) == (1200, 630)


def test_index_html_declares_open_graph_and_twitter_preview_tags() -> None:
    index_html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    demo_url = "https://carp-radar-demo-989844319790.europe-west2.run.app/"
    og_image_url = f"{demo_url}og-preview.png"

    assert 'property="og:type" content="website"' in index_html
    assert 'property="og:title"' in index_html
    assert 'property="og:description"' in index_html
    assert f'content="{demo_url}"' in index_html
    assert f'content="{og_image_url}"' in index_html
    assert 'property="og:image:width" content="1200"' in index_html
    assert 'property="og:image:height" content="630"' in index_html
    assert 'name="twitter:card" content="summary_large_image"' in index_html
    assert 'name="twitter:image"' in index_html
    assert "carp-radar-live" not in index_html