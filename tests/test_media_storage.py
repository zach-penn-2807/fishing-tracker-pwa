"""Headless unit tests for Step 7 R2 config, storage backends, and Demo media cleanup."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import BotoCoreError
from PIL import Image

from src.database.demo_sandbox import (
    cleanup_demo_sandboxes,
    clear_demo_sandbox,
    provision_demo_sandbox,
    release_demo_sandbox,
    reset_demo_sandbox,
)
from src.utils.media import (
    R2_ACCESS_KEY_ENV,
    R2_BUCKET_ENV,
    R2_ENDPOINT_ENV,
    R2_SECRET_KEY_ENV,
    LocalDiskMediaBackend,
    MediaQuotaError,
    MediaStorageError,
    R2MediaBackend,
    clear_local_test_media,
    delete_catch_photo,
    delete_catch_photos,
    describe_media_storage,
    get_demo_sandbox_media_dir,
    load_catch_photo,
    load_r2_config,
    resolve_media_backend,
    upload_catch_photo,
)


class _FakeS3Client:
    """In-memory stand-in for boto3 S3 client (zero network calls)."""

    def __init__(self, *, fail_put: bool = False, fail_get: bool = False) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.fail_put = fail_put
        self.fail_get = fail_get

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        if self.fail_put:
            raise BotoCoreError()
        assert ContentType == "image/webp"
        self.objects[(Bucket, Key)] = Body

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if self.fail_get:
            raise BotoCoreError()
        if (Bucket, Key) not in self.objects:
            raise KeyError("NoSuchKey")
        return {"Body": BytesIO(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.objects.pop((Bucket, Key), None)


def _sample_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (400, 300), color=(40, 110, 70))
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _valid_r2_env() -> dict[str, str]:
    return {
        R2_ENDPOINT_ENV: "https://acct123.r2.cloudflarestorage.com",
        R2_ACCESS_KEY_ENV: "test-access-key",
        R2_SECRET_KEY_ENV: "super-secret-value",
        R2_BUCKET_ENV: "dad-fishing-photos",
    }


def test_r2_config_unset_dotenv_suppression_and_validation(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(f"{k}={v}" for k, v in _valid_r2_env().items()),
        encoding="utf-8",
    )

    # Unset with no dotenv -> None
    assert load_r2_config(environ={}, env_file=tmp_path / "missing.env", allow_dotenv=True) is None

    # Under pytest, .env is suppressed automatically unless explicitly allowed
    assert load_r2_config(environ={"PYTEST_CURRENT_TEST": "1"}, env_file=env_file) is None

    # Explicitly allowing dotenv loads all four fields
    cfg = load_r2_config(environ={}, env_file=env_file, allow_dotenv=True)
    assert cfg is not None
    assert cfg.bucket_name == "dad-fishing-photos"

    # Half-configured fails loud
    partial = _valid_r2_env()
    partial.pop(R2_SECRET_KEY_ENV)
    with pytest.raises(ValueError, match=R2_SECRET_KEY_ENV):
        load_r2_config(environ=partial, allow_dotenv=False)

    # Bad endpoint scheme fails loud
    bad_url = _valid_r2_env()
    bad_url[R2_ENDPOINT_ENV] = "ftp://example.com"
    with pytest.raises(ValueError, match=R2_ENDPOINT_ENV):
        load_r2_config(environ=bad_url, allow_dotenv=False)


def test_live_routes_to_r2_while_test_and_demo_stay_local(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    demo_db = demo_dir / "demo_abc123.db"
    local_media = tmp_path / "media_local"
    fake_s3 = _FakeS3Client()

    live_backend, live_prefix = resolve_media_backend(
        db_path=live_db,
        live_db_path=live_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        s3_client=fake_s3,
    )
    assert isinstance(live_backend, R2MediaBackend)
    assert live_prefix == "live/catches"

    test_backend, test_prefix = resolve_media_backend(
        db_path=test_db,
        live_db_path=live_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        s3_client=fake_s3,
    )
    assert isinstance(test_backend, LocalDiskMediaBackend)
    assert test_prefix == "test/catches"

    demo_backend, demo_prefix = resolve_media_backend(
        db_path=demo_db,
        live_db_path=live_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        s3_client=fake_s3,
    )
    assert isinstance(demo_backend, LocalDiskMediaBackend)
    assert demo_prefix == "demo/demo_abc123/catches"


def test_r2_upload_load_delete_and_timeout_error_handling(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    fake_s3 = _FakeS3Client()
    raw = _sample_jpeg_bytes()

    key = upload_catch_photo(
        raw,
        db_path=live_db,
        live_db_path=live_db,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        s3_client=fake_s3,
    )
    assert key.startswith("live/catches/")
    assert key.endswith(".webp")

    loaded = load_catch_photo(
        key,
        db_path=live_db,
        live_db_path=live_db,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        s3_client=fake_s3,
    )
    assert loaded is not None and len(loaded) > 0

    assert delete_catch_photo(
        key,
        db_path=live_db,
        live_db_path=live_db,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        s3_client=fake_s3,
    )

    # Simulate timeout/network failure on upload -> raises MediaStorageError
    failing_s3 = _FakeS3Client(fail_put=True, fail_get=True)
    with pytest.raises(MediaStorageError, match="failed or timed out"):
        upload_catch_photo(
            raw,
            db_path=live_db,
            live_db_path=live_db,
            environ=_valid_r2_env(),
            allow_dotenv=False,
            s3_client=failing_s3,
        )

    # Simulate network failure on load -> returns None gracefully
    assert (
        load_catch_photo(
            key,
            db_path=live_db,
            live_db_path=live_db,
            environ=_valid_r2_env(),
            allow_dotenv=False,
            s3_client=failing_s3,
        )
        is None
    )


def test_local_disk_blocks_path_traversal_and_supports_bulk_cleanup(tmp_path: Path) -> None:
    local_media = tmp_path / "media_local"
    backend = LocalDiskMediaBackend(local_media)

    with pytest.raises(ValueError, match="Unsafe|Invalid"):
        backend.put_bytes("../escape.webp", b"bad")

    test_db = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    raw = _sample_jpeg_bytes()

    k1 = upload_catch_photo(raw, db_path=test_db, live_db_path=live_db, local_media_dir=local_media)
    k2 = upload_catch_photo(raw, db_path=test_db, live_db_path=live_db, local_media_dir=local_media)
    assert delete_catch_photos([k1, None, ""], db_path=test_db, live_db_path=live_db, local_media_dir=local_media) == 1
    assert load_catch_photo(k1, db_path=test_db, live_db_path=live_db, local_media_dir=local_media) is None
    assert load_catch_photo(k2, db_path=test_db, live_db_path=live_db, local_media_dir=local_media) is not None

    assert clear_local_test_media(local_media) is True
    assert load_catch_photo(k2, db_path=test_db, live_db_path=live_db, local_media_dir=local_media) is None


def test_demo_photo_quota_and_sandbox_lifecycle_cleanup(tmp_path: Path) -> None:
    demo_dir = tmp_path / "demo_sessions"
    live_db = tmp_path / "fishing.db"
    state: dict[str, Any] = {}
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

    demo_db = provision_demo_sandbox(
        state,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=7,
        now=now,
    )
    raw = _sample_jpeg_bytes()

    # Upload up to quota (2 for fast test), then 3rd raises MediaQuotaError
    upload_catch_photo(raw, db_path=demo_db, live_db_path=live_db, demo_dir=demo_dir, demo_max_photos=2)
    upload_catch_photo(raw, db_path=demo_db, live_db_path=live_db, demo_dir=demo_dir, demo_max_photos=2)
    with pytest.raises(MediaQuotaError, match="Demo photo limit reached"):
        upload_catch_photo(raw, db_path=demo_db, live_db_path=live_db, demo_dir=demo_dir, demo_max_photos=2)

    media_dir = get_demo_sandbox_media_dir(demo_db, demo_dir=demo_dir)
    assert media_dir.exists()

    # Clear sandbox wipes media folder
    clear_demo_sandbox(demo_db, live_db_path=live_db, now=now)
    assert not media_dir.exists()

    # Upload again, then reset sandbox wipes media folder
    upload_catch_photo(raw, db_path=demo_db, live_db_path=live_db, demo_dir=demo_dir, demo_max_photos=2)
    assert media_dir.exists()
    reset_demo_sandbox(demo_db, live_db_path=live_db, session_count=1, rng_seed=8, now=now)
    assert not media_dir.exists()

    # Upload again, then release_demo_sandbox wipes media folder
    upload_catch_photo(raw, db_path=demo_db, live_db_path=live_db, demo_dir=demo_dir, demo_max_photos=2)
    assert media_dir.exists()
    assert release_demo_sandbox(state, demo_dir=demo_dir) is True
    assert not media_dir.exists()

    # Expired sandbox cleanup wipes media folder too
    state2: dict[str, Any] = {}
    demo_db2 = provision_demo_sandbox(
        state2,
        demo_dir=demo_dir,
        live_db_path=live_db,
        session_count=1,
        rng_seed=9,
        now=now,
    )
    upload_catch_photo(raw, db_path=demo_db2, live_db_path=live_db, demo_dir=demo_dir, demo_max_photos=2)
    media_dir2 = get_demo_sandbox_media_dir(demo_db2, demo_dir=demo_dir)
    assert media_dir2.exists()

    cleanup_demo_sandboxes(
        demo_dir=demo_dir,
        max_age_seconds=60,
        now=now + timedelta(minutes=5),
    )
    assert not media_dir2.exists()


def test_describe_media_storage_never_leaks_secrets_and_masks_demo(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    demo_dir = tmp_path / "demo_sessions"
    demo_db = demo_dir / "demo_xyz.db"

    live_status = describe_media_storage(
        db_path=live_db,
        live_db_path=live_db,
        environ=_valid_r2_env(),
        allow_dotenv=False,
    )
    assert live_status.is_cloud is True
    assert "dad-fishing-photos" in live_status.target
    assert "super-secret-value" not in live_status.target
    assert "test-access-key" not in live_status.target

    demo_status = describe_media_storage(
        db_path=demo_db,
        live_db_path=live_db,
        demo_dir=demo_dir,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        is_demo_mode=True,
    )
    assert demo_status.is_cloud is False
    assert "dad-fishing-photos" not in demo_status.target