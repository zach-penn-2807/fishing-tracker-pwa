"""Generate zero-dependency placeholder carp PNG icons in static/.

Run once with:
    uv run python scripts/generate_placeholder_icons.py

To replace with final artwork later, simply overwrite:
    static/icon-180.png
    static/icon-192.png
    static/icon-512.png
"""

from __future__ import annotations

from pathlib import Path
import struct
import zlib

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "static"

BG_RGB = (27, 127, 92)       # #1B7F5C (matches .streamlit/config.toml primaryColor)
RING_RGB = (22, 104, 75)     # Subtle darker green border ring
CARP_RGB = (247, 249, 248)   # #F7F9F8 (matches backgroundColor)
EYE_RGB = (17, 26, 22)       # #111A16 (matches textColor)

ICON_SIZES = (180, 192, 512)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    chunk = chunk_type + data
    return (
        struct.pack(">I", len(data))
        + chunk
        + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)
    )


def write_png(path: Path, width: int, height: int, rows: list[bytes]) -> None:
    """Write an uncompressed-filter RGB PNG file from raw scanline byte rows."""
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + row for row in rows)
    idat = zlib.compress(raw, level=9)

    png_bytes = (
        signature
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes)


def _pixel_color(nx: float, ny: float) -> tuple[int, int, int]:
    """Return RGB color for normalized coordinates nx, ny in [-1.0, 1.0]."""
    # Subtle circular badge ring
    r2 = nx * nx + ny * ny
    if 0.80 <= r2 <= 0.92:
        return RING_RGB

    # Carp eye (near right/head side)
    ex = (nx - 0.34) / 0.055
    ey = (ny + 0.05) / 0.055
    if ex * ex + ey * ey <= 1.0:
        return EYE_RGB

    # Main carp body (horizontal ellipse slightly shifted right)
    bx = (nx - 0.06) / 0.48
    by = ny / 0.25
    in_body = (bx * bx + by * by) <= 1.0

    # Dorsal fin (upper arc on back)
    dx = (nx + 0.02) / 0.26
    dy = (ny + 0.20) / 0.14
    in_dorsal = (ny < -0.10) and ((dx * dx + dy * dy) <= 1.0)

    # Forked tail fin (left side triangle with V-notch)
    in_tail = False
    if -0.74 <= nx <= -0.34:
        t = (-0.34 - nx) / 0.40  # 0 at tail base, 1 at tail tip
        half_h = 0.08 + 0.26 * t
        notch_h = 0.14 * max(0.0, (t - 0.55) / 0.45)
        if notch_h <= abs(ny) <= half_h:
            in_tail = True

    if in_body or in_dorsal or in_tail:
        return CARP_RGB

    return BG_RGB


def render_carp_icon(size: int) -> list[bytes]:
    """Render a square RGB placeholder carp icon of `size x size` pixels."""
    rows: list[bytes] = []
    half = size / 2.0
    for y in range(size):
        ny = (y + 0.5 - half) / half
        row = bytearray(size * 3)
        idx = 0
        for x in range(size):
            nx = (x + 0.5 - half) / half
            r, g, b = _pixel_color(nx, ny)
            row[idx] = r
            row[idx + 1] = g
            row[idx + 2] = b
            idx += 3
        rows.append(bytes(row))
    return rows


def main() -> None:
    for size in ICON_SIZES:
        out_path = STATIC_DIR / f"icon-{size}.png"
        write_png(out_path, size, size, render_carp_icon(size))
        print(f"Generated {out_path.relative_to(REPO_ROOT)} ({size}x{size})")


if __name__ == "__main__":
    main()