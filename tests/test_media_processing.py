"""Headless unit tests for Step 7 image processing (Pillow + pillow-heif)."""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from src.utils.media import (
    MAX_IMAGE_EDGE_PX,
    PROCESSED_CONTENT_TYPE,
    process_catch_image,
)


def _make_image_bytes(
    size: tuple[int, int],
    *,
    fmt: str = "JPEG",
    mode: str = "RGB",
    color: tuple[int, ...] = (30, 120, 80),
    exif: Image.Exif | None = None,
) -> bytes:
    img = Image.new(mode, size, color=color)
    buf = BytesIO()
    save_kwargs: dict[str, object] = {"format": fmt}
    if exif is not None:
        save_kwargs["exif"] = exif.tobytes()
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def test_rejects_empty_oversized_and_corrupt_inputs() -> None:
    with pytest.raises(ValueError, match="empty"):
        process_catch_image(b"")

    with pytest.raises(ValueError, match="too large"):
        process_catch_image(b"x" * 2048, max_input_bytes=1024)

    with pytest.raises(ValueError, match="Unsupported or corrupted"):
        process_catch_image(b"definitely-not-an-image")


def test_resizes_landscape_and_portrait_to_max_edge_without_upscaling() -> None:
    # Landscape 2560x1280 -> 1280x640
    landscape_raw = _make_image_bytes((2560, 1280), fmt="JPEG")
    landscape_out = process_catch_image(landscape_raw)
    assert landscape_out.width == MAX_IMAGE_EDGE_PX
    assert landscape_out.height == 640
    assert landscape_out.content_type == PROCESSED_CONTENT_TYPE
    assert landscape_out.size_bytes == len(landscape_out.data)

    # Portrait 1200x2400 -> 640x1280
    portrait_raw = _make_image_bytes((1200, 2400), fmt="PNG")
    portrait_out = process_catch_image(portrait_raw)
    assert portrait_out.width == 640
    assert portrait_out.height == MAX_IMAGE_EDGE_PX

    # Small image 640x480 stays 640x480 (never upscaled)
    small_raw = _make_image_bytes((640, 480), fmt="JPEG")
    small_out = process_catch_image(small_raw)
    assert (small_out.width, small_out.height) == (640, 480)


def test_auto_orients_exif_and_strips_gps_and_camera_metadata() -> None:
    exif = Image.Exif()
    exif[274] = 6  # Orientation: Rotate 90 CW (turns 800x400 into 400x800)
    exif[271] = "Apple"  # Make
    exif[272] = "iPhone 17e"  # Model
    exif[34853] = {1: "N", 2: (52.0, 2.0, 30.0)}  # GPSInfo IFD pointer tag

    raw = _make_image_bytes((800, 400), fmt="JPEG", exif=exif)
    processed = process_catch_image(raw)

    assert (processed.width, processed.height) == (400, 800)

    with Image.open(BytesIO(processed.data)) as out_img:
        assert out_img.format == "WEBP"
        assert len(out_img.getexif()) == 0
        assert "exif" not in out_img.info


def test_converts_rgba_png_transparency_cleanly_to_rgb_webp() -> None:
    raw = _make_image_bytes((400, 300), fmt="PNG", mode="RGBA", color=(20, 90, 60, 128))
    processed = process_catch_image(raw)

    with Image.open(BytesIO(processed.data)) as out_img:
        assert out_img.format == "WEBP"
        assert out_img.mode == "RGB"
        assert out_img.size == (400, 300)


def test_decodes_iphone_heic_format_to_webp() -> None:
    raw_heic = _make_image_bytes((1600, 1200), fmt="HEIF")
    processed = process_catch_image(raw_heic)

    assert processed.width == MAX_IMAGE_EDGE_PX
    assert processed.height == 960
    with Image.open(BytesIO(processed.data)) as out_img:
        assert out_img.format == "WEBP"