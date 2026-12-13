"""Catch photo processing (Pillow + pillow-heif) and private R2 / local-disk storage."""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import boto3
import pillow_heif
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps, UnidentifiedImageError

from src.database.config import DEFAULT_ENV_FILE
from src.database.env import DEMO_SESSIONS_DIR, LIVE_DB_PATH, is_demo_db_path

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

R2_ENDPOINT_ENV = "R2_ENDPOINT_URL"
R2_ACCESS_KEY_ENV = "R2_ACCESS_KEY_ID"
R2_SECRET_KEY_ENV = "R2_SECRET_ACCESS_KEY"
R2_BUCKET_ENV = "R2_BUCKET_NAME"
VALID_R2_SCHEMES = frozenset({"https", "http"})
R2_TIMEOUT_SECONDS = 3

LOCAL_MEDIA_DIR = Path("data/media_local")
DEMO_MAX_PHOTOS = 5


class MediaStorageError(RuntimeError):
    """Raised when uploading a photo to the storage backend fails or times out."""


class MediaQuotaError(ValueError):
    """Raised when a visitor exceeds the per-sandbox Demo photo limit."""


@dataclass(frozen=True)
class ProcessedImage:
    """Compressed, privacy-stripped WebP image ready for storage."""

    data: bytes
    width: int
    height: int
    size_bytes: int
    content_type: str = PROCESSED_CONTENT_TYPE


@dataclass(frozen=True)
class R2Config:
    """Validated credentials for a private Cloudflare R2 bucket."""

    endpoint_url: str
    access_key_id: str
    secret_access_key: str
    bucket_name: str


@dataclass(frozen=True)
class MediaStorageStatus:
    """Secret-free status descriptor for Dev Tools UI labels."""

    label: str
    target: str
    is_cloud: bool


class MediaBackend(Protocol):
    """Storage interface shared by Cloudflare R2 and local-disk backends."""

    def put_bytes(
        self,
        photo_key: str,
        data: bytes,
        content_type: str = PROCESSED_CONTENT_TYPE,
    ) -> None: ...

    def get_bytes(self, photo_key: str) -> bytes | None: ...

    def delete_object(self, photo_key: str) -> bool: ...


# --- Image Processing Pipeline ---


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


# --- R2 Configuration Loader ---


def _is_running_under_pytest(environ: Mapping[str, str]) -> bool:
    return "PYTEST_CURRENT_TEST" in environ


def _parse_env_file(env_file: Path) -> dict[str, str]:
    if not env_file.exists():
        return {}

    parsed: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and (
            (value.startswith('"') and value.endswith('"'))
            or (value.startswith("'") and value.endswith("'"))
        ):
            value = value[1:-1]

        if key:
            parsed[key] = value

    return parsed


def load_r2_config(
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    *,
    allow_dotenv: bool | None = None,
) -> R2Config | None:
    """Resolve Cloudflare R2 credentials from env vars or .env (suppressed under pytest).

    Returns:
        R2Config if all four R2_* variables are configured.
        None if none are configured (signalling local-disk fallback).

    Raises:
        ValueError: If credentials are partially configured or endpoint URL is invalid.
    """
    env_map = os.environ if environ is None else environ
    values = {
        R2_ENDPOINT_ENV: str(env_map.get(R2_ENDPOINT_ENV, "")).strip(),
        R2_ACCESS_KEY_ENV: str(env_map.get(R2_ACCESS_KEY_ENV, "")).strip(),
        R2_SECRET_KEY_ENV: str(env_map.get(R2_SECRET_KEY_ENV, "")).strip(),
        R2_BUCKET_ENV: str(env_map.get(R2_BUCKET_ENV, "")).strip(),
    }

    use_dotenv = (
        not _is_running_under_pytest(env_map) if allow_dotenv is None else allow_dotenv
    )
    if use_dotenv and env_file is not None and not all(values.values()):
        dotenv_values = _parse_env_file(Path(env_file))
        for key, current in values.items():
            if not current:
                values[key] = dotenv_values.get(key, "").strip()

    if not any(values.values()):
        return None

    missing = [key for key, val in values.items() if not val]
    if missing:
        raise ValueError(
            f"Incomplete Cloudflare R2 configuration: missing {', '.join(missing)}. "
            "Set all four R2_* variables, or unset all four to use local disk storage."
        )

    endpoint_url = values[R2_ENDPOINT_ENV]
    parsed = urlparse(endpoint_url)
    if parsed.scheme not in VALID_R2_SCHEMES or not parsed.netloc:
        raise ValueError(
            f"Invalid {R2_ENDPOINT_ENV}: expected an https:// endpoint URL with a hostname."
        )

    return R2Config(
        endpoint_url=endpoint_url,
        access_key_id=values[R2_ACCESS_KEY_ENV],
        secret_access_key=values[R2_SECRET_KEY_ENV],
        bucket_name=values[R2_BUCKET_ENV],
    )


# --- Storage Backends & Key Validation ---


def _validate_photo_key(photo_key: str) -> str:
    """Validate an object key and block empty strings or path-traversal segments."""
    cleaned = photo_key.strip()
    if not cleaned or cleaned.startswith("/") or "\\" in cleaned:
        raise ValueError(f"Invalid photo key: {photo_key!r}")
    parts = cleaned.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Unsafe photo key: {photo_key!r}")
    return cleaned


class LocalDiskMediaBackend:
    """Offline local-disk storage backend for Test mode, Demo sandboxes, and pytest."""

    def __init__(self, root_dir: Path | str, *, max_files: int | None = None) -> None:
        self.root_dir = Path(root_dir)
        self.max_files = max_files

    def _resolve_target(self, photo_key: str) -> Path:
        clean_key = _validate_photo_key(photo_key)
        root_resolved = self.root_dir.resolve()
        target = (root_resolved / clean_key).resolve()
        try:
            target.relative_to(root_resolved)
        except ValueError as err:
            raise ValueError(f"Photo key escapes storage root: {photo_key!r}") from err
        return target

    def _count_stored_files(self) -> int:
        if not self.root_dir.exists():
            return 0
        return sum(1 for path in self.root_dir.rglob("*.webp") if path.is_file())

    def put_bytes(
        self,
        photo_key: str,
        data: bytes,
        content_type: str = PROCESSED_CONTENT_TYPE,
    ) -> None:
        target = self._resolve_target(photo_key)
        if self.max_files is not None and not target.exists():
            if self._count_stored_files() >= self.max_files:
                raise MediaQuotaError(
                    f"Demo photo limit reached (max {self.max_files} photos per sandbox). "
                    "Remove an existing photo or clear the Demo sandbox to upload another."
                )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError as err:
            raise MediaStorageError(f"Could not save photo to local storage: {err}") from err

    def get_bytes(self, photo_key: str) -> bytes | None:
        try:
            target = self._resolve_target(photo_key)
            if not target.is_file():
                return None
            return target.read_bytes()
        except (ValueError, OSError):
            return None

    def delete_object(self, photo_key: str) -> bool:
        try:
            target = self._resolve_target(photo_key)
            if not target.is_file():
                return False
            target.unlink()
            return True
        except (ValueError, OSError):
            return False


class R2MediaBackend:
    """Private Cloudflare R2 object storage backend via boto3 S3-compatible API."""

    def __init__(
        self,
        config: R2Config,
        *,
        s3_client: Any | None = None,
        timeout_seconds: int = R2_TIMEOUT_SECONDS,
    ) -> None:
        self.config = config
        self._client = (
            s3_client
            if s3_client is not None
            else boto3.client(
                "s3",
                endpoint_url=config.endpoint_url,
                aws_access_key_id=config.access_key_id,
                aws_secret_access_key=config.secret_access_key,
                region_name="auto",
                config=BotoConfig(
                    connect_timeout=timeout_seconds,
                    read_timeout=timeout_seconds,
                    retries={"max_attempts": 1},
                ),
            )
        )

    def put_bytes(
        self,
        photo_key: str,
        data: bytes,
        content_type: str = PROCESSED_CONTENT_TYPE,
    ) -> None:
        clean_key = _validate_photo_key(photo_key)
        try:
            self._client.put_object(
                Bucket=self.config.bucket_name,
                Key=clean_key,
                Body=data,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError, OSError) as err:
            raise MediaStorageError(
                "Cloud photo upload failed or timed out — catch saved without photo."
            ) from err

    def get_bytes(self, photo_key: str) -> bytes | None:
        try:
            clean_key = _validate_photo_key(photo_key)
            response = self._client.get_object(
                Bucket=self.config.bucket_name,
                Key=clean_key,
            )
            body = response.get("Body")
            return body.read() if body is not None else None
        except (ValueError, BotoCoreError, ClientError, OSError):
            return None

    def delete_object(self, photo_key: str) -> bool:
        try:
            clean_key = _validate_photo_key(photo_key)
            self._client.delete_object(
                Bucket=self.config.bucket_name,
                Key=clean_key,
            )
            return True
        except (ValueError, BotoCoreError, ClientError, OSError):
            return False


# --- Pure db_path Routing & High-Level Operations ---


def get_demo_sandbox_media_dir(
    db_path: Path | str,
    *,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
) -> Path:
    """Return the isolated media subfolder for a Demo sandbox SQLite file."""
    return Path(demo_dir) / "media" / Path(db_path).stem


def cleanup_demo_sandbox_media(
    db_path: Path | str,
    *,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
) -> bool:
    """Delete a Demo sandbox's local media subfolder if it exists."""
    media_dir = get_demo_sandbox_media_dir(db_path, demo_dir=demo_dir)
    if not media_dir.exists():
        return False
    shutil.rmtree(media_dir, ignore_errors=True)
    return True


def clear_local_test_media(local_media_dir: Path | str = LOCAL_MEDIA_DIR) -> bool:
    """Remove all locally stored Test mode catch photos under data/media_local/test."""
    test_dir = Path(local_media_dir) / "test"
    if not test_dir.exists():
        return False
    shutil.rmtree(test_dir, ignore_errors=True)
    return True


def _is_canonical_live_path(
    db_path: Path | str | None,
    live_db_path: Path | str = LIVE_DB_PATH,
) -> bool:
    if db_path is None:
        return True
    if str(db_path) == ":memory:":
        return False
    return Path(db_path).resolve() == Path(live_db_path).resolve()


def resolve_media_backend(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    s3_client: Any | None = None,
    demo_max_photos: int = DEMO_MAX_PHOTOS,
) -> tuple[MediaBackend, str]:
    """Resolve the active (MediaBackend, key_prefix) purely from ``db_path``."""
    target = Path(db_path) if db_path is not None else Path(live_db_path)

    if is_demo_db_path(target, demo_dir=demo_dir):
        sandbox_dir = get_demo_sandbox_media_dir(target, demo_dir=demo_dir)
        return (
            LocalDiskMediaBackend(sandbox_dir, max_files=demo_max_photos),
            f"demo/{target.stem}/catches",
        )

    if _is_canonical_live_path(target, live_db_path=live_db_path):
        r2_cfg = load_r2_config(
            environ=environ,
            env_file=env_file,
            allow_dotenv=allow_dotenv,
        )
        if r2_cfg is not None:
            return R2MediaBackend(r2_cfg, s3_client=s3_client), "live/catches"
        return LocalDiskMediaBackend(local_media_dir), "live/catches"

    return LocalDiskMediaBackend(local_media_dir), "test/catches"


def describe_media_storage(
    db_path: Path | str | None = None,
    *,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    is_demo_mode: bool = False,
) -> MediaStorageStatus:
    """Return a secret-free storage descriptor for Dev Tools (masks R2 in Demo mode)."""
    target = Path(db_path) if db_path is not None else Path(live_db_path)
    if is_demo_mode or is_demo_db_path(target, demo_dir=demo_dir):
        return MediaStorageStatus(
            label="Isolated Demo Sandbox (Local Disk)",
            target=f"Ephemeral (max {DEMO_MAX_PHOTOS} photos)",
            is_cloud=False,
        )

    if _is_canonical_live_path(target, live_db_path=live_db_path):
        r2_cfg = load_r2_config(
            environ=environ,
            env_file=env_file,
            allow_dotenv=allow_dotenv,
        )
        if r2_cfg is not None:
            return MediaStorageStatus(
                label="Cloudflare R2",
                target=f"private bucket: {r2_cfg.bucket_name}",
                is_cloud=True,
            )

    return MediaStorageStatus(
        label="Local Disk",
        target=str(Path(local_media_dir)),
        is_cloud=False,
    )


def upload_catch_photo(
    raw_bytes: bytes,
    *,
    db_path: Path | str | None = None,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    s3_client: Any | None = None,
    demo_max_photos: int = DEMO_MAX_PHOTOS,
) -> str:
    """Process a raw catch image to WebP, store it in the active backend, and return photo_key."""
    processed = process_catch_image(raw_bytes)
    backend, key_prefix = resolve_media_backend(
        db_path=db_path,
        live_db_path=live_db_path,
        demo_dir=demo_dir,
        local_media_dir=local_media_dir,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
        s3_client=s3_client,
        demo_max_photos=demo_max_photos,
    )
    photo_key = f"{key_prefix}/{uuid.uuid4().hex}.webp"
    backend.put_bytes(photo_key, processed.data, content_type=processed.content_type)
    return photo_key


def load_catch_photo(
    photo_key: str | None,
    *,
    db_path: Path | str | None = None,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    s3_client: Any | None = None,
) -> bytes | None:
    """Fetch WebP bytes for ``photo_key`` from the active backend, or None if unavailable."""
    if not photo_key or not photo_key.strip():
        return None
    backend, _ = resolve_media_backend(
        db_path=db_path,
        live_db_path=live_db_path,
        demo_dir=demo_dir,
        local_media_dir=local_media_dir,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
        s3_client=s3_client,
    )
    return backend.get_bytes(photo_key)


def delete_catch_photo(
    photo_key: str | None,
    *,
    db_path: Path | str | None = None,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    s3_client: Any | None = None,
) -> bool:
    """Delete a single stored photo object cleanly (best-effort, no-op if blank)."""
    if not photo_key or not photo_key.strip():
        return False
    backend, _ = resolve_media_backend(
        db_path=db_path,
        live_db_path=live_db_path,
        demo_dir=demo_dir,
        local_media_dir=local_media_dir,
        environ=environ,
        env_file=env_file,
        allow_dotenv=allow_dotenv,
        s3_client=s3_client,
    )
    return backend.delete_object(photo_key)


def delete_catch_photos(
    photo_keys: Iterable[str | None],
    *,
    db_path: Path | str | None = None,
    live_db_path: Path | str = LIVE_DB_PATH,
    demo_dir: Path | str = DEMO_SESSIONS_DIR,
    local_media_dir: Path | str = LOCAL_MEDIA_DIR,
    environ: Mapping[str, str] | None = None,
    env_file: Path | str | None = DEFAULT_ENV_FILE,
    allow_dotenv: bool | None = None,
    s3_client: Any | None = None,
) -> int:
    """Delete multiple stored photo objects and return the count successfully removed."""
    removed = 0
    for key in photo_keys:
        if delete_catch_photo(
            key,
            db_path=db_path,
            live_db_path=live_db_path,
            demo_dir=demo_dir,
            local_media_dir=local_media_dir,
            environ=environ,
            env_file=env_file,
            allow_dotenv=allow_dotenv,
            s3_client=s3_client,
        ):
            removed += 1
    return removed