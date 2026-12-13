"""Catch photo processing (Pillow + pillow-heif) and media utilities."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

# Register native Apple HEIC/HEIF decoding with Pillow on module import.
pillow_heif.register_heif_opener()

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB raw upload guard
MAX_IMAGE_EDGE_PX = 1280
DEFAULT_WEBP_QUALITY = 80
PROCESSED_CONTENT_TYPE = "image/webp"
SUPPORTED_UPLOAD_EXTENSIONS: tuple[str, ...] = (
    "jpg",
    "jpeg",
    "png",
    "heic",
    "heif",
    "webp",
)


@dataclass(frozen=True)
class ProcessedImage:
    """Compressed, privacy-stripped WebP image ready for storage."""

    data: bytes
    width: int
    height: int
    size_bytes: int
    content_type: str = PROCESSED_CONTENT_TYPE


def _to_clean_rgb(img: Image.Image) -> Image.Image:
    """Convert any image mode to a clean RGB image with zero carried-over metadata."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background

    rgb = img.convert("RGB")
    # Build a fresh image from raw pixel bytes so no EXIF/GPS/XMP info dicts survive.
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)
    return clean


def process_catch_image(
    raw_bytes: bytes,
    *,
    max_edge: int = MAX_IMAGE_EDGE_PX,
    quality: int = DEFAULT_WEBP_QUALITY,
    max_input_bytes: int = MAX_UPLOAD_BYTES,
) -> ProcessedImage:
    """Validate, auto-orient, strip GPS/EXIF metadata, resize, and encode a catch photo as WebP.

    Raises:
        ValueError: If the payload is empty, exceeds ``max_input_bytes``, or is not a valid image.
    """
    if not raw_bytes:
        raise ValueError("Uploaded photo is empty.")
    if len(raw_bytes) > max_input_bytes:
        max_mb = max_input_bytes / (1024 * 1024)
        raise ValueError(
            f"Photo is too large (max {max_mb:.0f} MB). Please choose a smaller image."
        )

    try:
        with Image.open(BytesIO(raw_bytes)) as opened:
            opened.load()
            oriented = ImageOps.exif_transpose(opened)
            clean_rgb = _to_clean_rgb(oriented)
    except (UnidentifiedImageError, OSError) as err:
        raise ValueError(
            "Unsupported or corrupted image file. Please upload a JPEG, PNG, or HEIC photo."
        ) from err

    if max_edge <= 0:
        raise ValueError("max_edge must be greater than zero.")

    clean_rgb.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

    out_buf = BytesIO()
    clean_rgb.save(
        out_buf,
        format="WEBP",
        quality=quality,
        method=4,
    )
    out_bytes = out_buf.getvalue()

    return ProcessedImage(
        data=out_bytes,
        width=clean_rgb.width,
        height=clean_rgb.height,
        size_bytes=len(out_bytes),
    )