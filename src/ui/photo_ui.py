"""Shared catch photo UI controls, cached thumbnail rendering, and headless lifecycle helpers."""

from __future__ import annotations

from collections.abc import Iterable, MutableMapping
from pathlib import Path
from typing import Any

import streamlit as st

from src.utils.media import (
    SUPPORTED_UPLOAD_EXTENSIONS,
    MediaQuotaError,
    MediaStorageError,
    delete_catch_photos,
    load_catch_photo,
    upload_catch_photo,
)

NEW_CATCH_PHOTO_NONCE_KEY = "log_new_photo_nonce"
THUMBNAIL_WIDTH_PX = 140


@st.cache_data(ttl=600, max_entries=64, show_spinner=False)
def _cached_load_photo_bytes(photo_key: str, db_path_str: str) -> bytes | None:
    """Cache private WebP bytes in memory so scrolling does not re-fetch from R2."""
    db_path: Path | None = Path(db_path_str) if db_path_str else None
    return load_catch_photo(photo_key, db_path=db_path)


def clear_photo_cache() -> None:
    """Clear the in-memory Streamlit photo cache (called after deletions/replacements)."""
    _cached_load_photo_bytes.clear()


def bump_new_catch_photo_nonce(session_state: MutableMapping[str, Any]) -> int:
    """Increment the Log Catch uploader nonce so Streamlit resets the file picker after submit."""
    next_val = int(session_state.get(NEW_CATCH_PHOTO_NONCE_KEY, 0)) + 1
    session_state[NEW_CATCH_PHOTO_NONCE_KEY] = next_val
    return next_val


def upload_optional_catch_photo(
    raw_bytes: bytes | None,
    *,
    db_path: Path | str | None = None,
    **media_kwargs: Any,
) -> tuple[str | None, str | None]:
    """Process and store an optional new-catch photo without blocking catch creation.

    Returns ``(photo_key, notice)``. On upload/validation failure, returns ``(None, warning)``
    so the catch still saves immediately and the user can attach a photo later in Edit.
    """
    if not raw_bytes:
        return None, None
    try:
        key = upload_catch_photo(raw_bytes, db_path=db_path, **media_kwargs)
        return key, None
    except (ValueError, MediaQuotaError) as err:
        return None, f"Catch saved without photo: {err}"
    except MediaStorageError as err:
        return None, f"{err} Attach it later in Edit."


def resolve_photo_for_catch_edit(
    existing_photo_key: str | None,
    new_raw_bytes: bytes | None,
    *,
    remove_photo: bool = False,
    db_path: Path | str | None = None,
    **media_kwargs: Any,
) -> tuple[dict[str, Any], list[str], str | None]:
    """Resolve DB update kwargs and post-commit obsolete keys for inline catch edits.

    Returns ``(update_kwargs, obsolete_keys_to_delete, notice)``.
    An empty ``update_kwargs`` dict preserves the existing ``photo_key`` via sentinel defaults.
    """
    existing = existing_photo_key.strip() if existing_photo_key else None

    if new_raw_bytes:
        try:
            new_key = upload_catch_photo(new_raw_bytes, db_path=db_path, **media_kwargs)
        except (ValueError, MediaQuotaError) as err:
            return {}, [], f"Photo not updated: {err}"
        except MediaStorageError as err:
            return {}, [], f"Photo not updated: {err}"

        obsolete = [existing] if existing and existing != new_key else []
        return {"photo_key": new_key}, obsolete, None

    if remove_photo and existing:
        return {"photo_key": None}, [existing], None

    return {}, [], None


def cleanup_deleted_catch_photos(
    photo_keys: Iterable[str | None],
    *,
    db_path: Path | str | None = None,
    **media_kwargs: Any,
) -> int:
    """Delete orphaned photo objects after a DB commit and clear the image cache if needed."""
    keys = [k for k in photo_keys if k and k.strip()]
    if not keys:
        return 0
    removed = delete_catch_photos(keys, db_path=db_path, **media_kwargs)
    clear_photo_cache()
    return removed


def render_new_catch_photo_uploader(session_state: MutableMapping[str, Any]) -> bytes | None:
    """Render the optional photo picker for new catch creation with nonce-based reset."""
    nonce = int(session_state.get(NEW_CATCH_PHOTO_NONCE_KEY, 0))
    uploaded = st.file_uploader(
        "Catch Photo (optional)",
        type=list(SUPPORTED_UPLOAD_EXTENSIONS),
        key=f"log_new_photo_uploader_{nonce}",
        help="JPEG, PNG, or iPhone HEIC (max 10 MB). GPS metadata is stripped automatically.",
    )
    return uploaded.getvalue() if uploaded is not None else None


def render_catch_photo_editor_controls(
    existing_photo_key: str | None,
    *,
    key_prefix: str,
    db_path: Path | str | None = None,
) -> tuple[bytes | None, bool]:
    """Render photo preview, Remove checkbox, and Replace/Attach uploader inside Inline Edit."""
    remove_checked = False
    if existing_photo_key:
        db_key = str(db_path) if db_path is not None else ""
        img_bytes = _cached_load_photo_bytes(existing_photo_key, db_key)
        p_col, opt_col = st.columns([1, 2])
        with p_col:
            if img_bytes:
                st.image(img_bytes, width=110)
            else:
                st.caption("Photo unavailable in this environment.")
        with opt_col:
            remove_checked = st.checkbox(
                "Remove current photo",
                value=False,
                key=f"{key_prefix}_remove_photo",
            )

    uploader_label = "Replace photo (optional)" if existing_photo_key else "Attach photo (optional)"
    uploaded = st.file_uploader(
        uploader_label,
        type=list(SUPPORTED_UPLOAD_EXTENSIONS),
        key=f"{key_prefix}_photo_upload",
        help="JPEG, PNG, or iPhone HEIC (max 10 MB). GPS metadata is stripped automatically.",
    )
    new_bytes = uploaded.getvalue() if uploaded is not None else None
    return new_bytes, remove_checked


def render_catch_photo_card(
    photo_key: str | None,
    *,
    db_path: Path | str | None = None,
    caption: str = "",
) -> None:
    """Render a compact catch photo thumbnail with a tap-to-view full-size popover."""
    if not photo_key:
        return

    db_key = str(db_path) if db_path is not None else ""
    img_bytes = _cached_load_photo_bytes(photo_key, db_key)
    if not img_bytes:
        st.caption("📷 Photo unavailable in this environment.")
        return

    thumb_col, view_col = st.columns([1, 2])
    with thumb_col:
        st.image(img_bytes, width=THUMBNAIL_WIDTH_PX)
    with view_col:
        with st.popover("🔍 View photo"):
            st.image(img_bytes, caption=caption or None, use_container_width=True)