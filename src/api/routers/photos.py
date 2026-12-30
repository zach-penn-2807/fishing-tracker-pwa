"""FastAPI router for private, environment-isolated Catch Photos (``/api/photos``)."""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status

from src.api.dependencies import (
    RequestContext,
    get_request_context,
    should_record_demo_telemetry,
    validate_photo_key_for_context,
)
from src.api.schemas.photos_conditions import (
    PhotoDeleteResponseDTO,
    PhotoUploadResponseDTO,
)
from src.database.db import is_photo_key_in_use
from src.utils.media import (
    MAX_UPLOAD_BYTES,
    PROCESSED_CONTENT_TYPE,
    delete_catch_photo,
    load_catch_photo,
    upload_catch_photo,
)

router = APIRouter(prefix="/api", tags=["photos"])

_UPLOAD_CHUNK_BYTES = 64 * 1024
_PHOTO_CACHE_CONTROL = "private, max-age=3600"


async def _read_upload_bounded(
    upload: UploadFile,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> bytes:
    """Read an UploadFile in fixed chunks and abort with HTTP 413 if it exceeds max_bytes."""
    buf = bytearray()
    try:
        while True:
            chunk = await upload.read(_UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > max_bytes:
                max_mb = max_bytes // (1024 * 1024)
                raise HTTPException(
                    status_code=413,
                    detail=f"Photo is too large (max {max_mb} MB). Please choose a smaller image.",
                )
        return bytes(buf)
    finally:
        await upload.close()


def _compute_etag(data: bytes) -> str:
    """Return a strong quoted ETag derived from the stored WebP payload."""
    return f'"{hashlib.sha256(data).hexdigest()[:32]}"'


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Return True if an HTTP If-None-Match header matches ``etag``."""
    if not if_none_match:
        return False
    for raw_tag in if_none_match.split(","):
        tag = raw_tag.strip()
        if tag == "*":
            return True
        if tag.startswith("W/"):
            tag = tag[2:].strip()
        if tag == etag:
            return True
    return False


def _copy_set_cookie_headers(src: Response, dst: Response) -> None:
    """Preserve Set-Cookie headers written by dependencies when returning a custom Response."""
    for name, value in src.raw_headers:
        if name.lower() == b"set-cookie":
            dst.raw_headers.append((name, value))


def _require_validated_photo_key(photo_key: str, ctx: RequestContext) -> str:
    cleaned = validate_photo_key_for_context(photo_key, ctx)
    if not cleaned:
        raise ValueError("Photo key cannot be empty.")
    return cleaned


@router.post(
    "/photos",
    response_model=PhotoUploadResponseDTO,
    status_code=status.HTTP_201_CREATED,
)
async def upload_photo_endpoint(
    file: UploadFile = File(...),
    ctx: RequestContext = Depends(get_request_context),
) -> PhotoUploadResponseDTO:
    """Upload a catch photo (JPEG/PNG/HEIC/WebP <= 10 MB), strip EXIF/GPS, and store as WebP."""
    raw_bytes = await _read_upload_bounded(file)
    photo_key = upload_catch_photo(
        raw_bytes,
        db_path=ctx.active_db_path,
        **ctx.media_kwargs(),
    )
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "photo_uploaded",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            now=ctx.now,
        )
    return PhotoUploadResponseDTO(
        photo_key=photo_key,
        url=f"/api/photos/{photo_key}",
        content_type=PROCESSED_CONTENT_TYPE,
    )


@router.get("/photos/{photo_key:path}")
def get_photo_endpoint(
    photo_key: str,
    request: Request,
    response: Response,
    ctx: RequestContext = Depends(get_request_context),
) -> Response:
    """Stream private WebP photo bytes strictly from the caller's active environment backend."""
    clean_key = _require_validated_photo_key(photo_key, ctx)
    data = load_catch_photo(
        clean_key,
        db_path=ctx.active_db_path,
        **ctx.media_kwargs(),
    )
    if data is None:
        raise LookupError(f"Photo '{clean_key}' not found.")

    etag = _compute_etag(data)
    cache_headers = {
        "Cache-Control": _PHOTO_CACHE_CONTROL,
        "ETag": etag,
        "Vary": "Cookie",
        "X-Content-Type-Options": "nosniff",
    }

    if _etag_matches(request.headers.get("if-none-match"), etag):
        out = Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=cache_headers)
    else:
        out = Response(
            content=data,
            media_type=PROCESSED_CONTENT_TYPE,
            headers=cache_headers,
        )
    _copy_set_cookie_headers(response, out)
    return out


@router.delete("/photos/{photo_key:path}", response_model=PhotoDeleteResponseDTO)
def delete_photo_endpoint(
    photo_key: str,
    ctx: RequestContext = Depends(get_request_context),
) -> PhotoDeleteResponseDTO:
    """Delete an unattached photo from the caller's active environment backend."""
    clean_key = _require_validated_photo_key(photo_key, ctx)
    if is_photo_key_in_use(clean_key, db_path=ctx.active_db_path):
        raise HTTPException(
            status_code=409,
            detail=(
                "Photo is currently attached to a catch. "
                "Remove or replace it via the catch endpoint instead."
            ),
        )
    deleted = delete_catch_photo(
        clean_key,
        db_path=ctx.active_db_path,
        **ctx.media_kwargs(),
    )
    if not deleted:
        raise LookupError(f"Photo '{clean_key}' not found.")
    return PhotoDeleteResponseDTO(photo_key=clean_key, deleted=True)
