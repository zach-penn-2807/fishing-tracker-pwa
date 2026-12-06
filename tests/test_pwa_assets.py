"""Headless tests for PWA static PNG icons and web app manifest."""

from __future__ import annotations

import json
import struct
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "static"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == PNG_SIGNATURE, f"{path.name} is not a valid PNG file"
    assert raw[12:16] == b"IHDR", f"{path.name} missing IHDR chunk"
    width, height = struct.unpack(">II", raw[16:24])
    return width, height


def test_required_pwa_png_icons_exist_with_exact_dimensions() -> None:
    for expected_size in (180, 192, 512):
        icon_path = STATIC_DIR / f"icon-{expected_size}.png"
        assert icon_path.is_file(), f"Missing {icon_path}"
        assert _read_png_dimensions(icon_path) == (expected_size, expected_size)


def test_manifest_references_valid_png_icons_only() -> None:
    manifest_path = STATIC_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    icons = manifest.get("icons", [])
    assert len(icons) >= 2

    declared_sizes: set[str] = set()
    for icon in icons:
        src = icon["src"]
        assert src.startswith("/app/static/")
        assert src.endswith(".png")
        assert "icon.svg" not in src
        assert icon["type"] == "image/png"

        filename = src.removeprefix("/app/static/")
        icon_file = STATIC_DIR / filename
        assert icon_file.is_file(), f"Manifest icon missing on disk: {icon_file}"

        width, height = _read_png_dimensions(icon_file)
        assert icon["sizes"] == f"{width}x{height}"
        declared_sizes.add(icon["sizes"])

    assert "192x192" in declared_sizes
    assert "512x512" in declared_sizes