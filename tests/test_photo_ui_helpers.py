"""Headless unit tests for Step 5 catch photo UI lifecycle helpers."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

from src.ui.photo_ui import (
    NEW_CATCH_PHOTO_NONCE_KEY,
    bump_new_catch_photo_nonce,
    cleanup_deleted_catch_photos,
    resolve_photo_for_catch_edit,
    upload_optional_catch_photo,
)
from src.utils.media import load_catch_photo


def _make_jpeg(color: tuple[int, int, int] = (20, 120, 80)) -> bytes:
    img = Image.new("RGB", (320, 240), color=color)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_upload_optional_catch_photo_handles_none_success_and_non_blocking_errors(
    tmp_path: Path,
) -> None:
    test_db = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"

    # No file selected -> (None, None)
    assert upload_optional_catch_photo(None, db_path=test_db, live_db_path=live_db, local_media_dir=local_media) == (None, None)

    # Valid image -> returns photo_key and no warning
    key, notice = upload_optional_catch_photo(
        _make_jpeg(),
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert key is not None and key.startswith("test/catches/")
    assert notice is None
    assert load_catch_photo(key, db_path=test_db, live_db_path=live_db, local_media_dir=local_media) is not None

    # Corrupt bytes -> non-blocking warning, returns None photo_key so catch still saves
    bad_key, bad_notice = upload_optional_catch_photo(
        b"not-a-valid-image",
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert bad_key is None
    assert bad_notice is not None and "Catch saved without photo" in bad_notice


def test_resolve_photo_for_catch_edit_preserve_replace_remove_and_failed_replace(
    tmp_path: Path,
) -> None:
    test_db = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"

    old_key, _ = upload_optional_catch_photo(
        _make_jpeg((10, 80, 50)),
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert old_key is not None

    # 1. No changes -> empty kwargs (preserves photo_key via sentinel) and no deletions
    kwargs, obsolete, notice = resolve_photo_for_catch_edit(
        existing_photo_key=old_key,
        new_raw_bytes=None,
        remove_photo=False,
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert kwargs == {} and obsolete == [] and notice is None

    # 2. Failed replacement -> preserves existing photo and warns user
    kwargs, obsolete, notice = resolve_photo_for_catch_edit(
        existing_photo_key=old_key,
        new_raw_bytes=b"corrupt",
        remove_photo=False,
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert kwargs == {} and obsolete == []
    assert notice is not None and "Photo not updated" in notice

    # 3. Successful replacement -> returns new photo_key and marks old_key for post-commit cleanup
    kwargs, obsolete, notice = resolve_photo_for_catch_edit(
        existing_photo_key=old_key,
        new_raw_bytes=_make_jpeg((90, 40, 20)),
        remove_photo=False,
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert notice is None
    assert "photo_key" in kwargs and kwargs["photo_key"] != old_key
    assert obsolete == [old_key]

    removed = cleanup_deleted_catch_photos(
        obsolete,
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert removed == 1
    assert load_catch_photo(old_key, db_path=test_db, live_db_path=live_db, local_media_dir=local_media) is None

    # 4. Explicit remove -> sets photo_key=None and marks current key for deletion
    current_key = kwargs["photo_key"]
    rm_kwargs, rm_obsolete, rm_notice = resolve_photo_for_catch_edit(
        existing_photo_key=current_key,
        new_raw_bytes=None,
        remove_photo=True,
        db_path=test_db,
        live_db_path=live_db,
        local_media_dir=local_media,
    )
    assert rm_kwargs == {"photo_key": None}
    assert rm_obsolete == [current_key]
    assert rm_notice is None


def test_bump_new_catch_photo_nonce_increments_cleanly() -> None:
    state: dict[str, int] = {}
    assert bump_new_catch_photo_nonce(state) == 1
    assert state[NEW_CATCH_PHOTO_NONCE_KEY] == 1
    assert bump_new_catch_photo_nonce(state) == 2