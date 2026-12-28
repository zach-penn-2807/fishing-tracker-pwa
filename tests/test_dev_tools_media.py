"""Headless unit tests for Step 6 Dev Tools media storage status labels."""

from __future__ import annotations

from pathlib import Path

from src.services.app_service import format_media_storage_status
from src.utils.media import (
    R2_ACCESS_KEY_ENV,
    R2_BUCKET_ENV,
    R2_ENDPOINT_ENV,
    R2_SECRET_KEY_ENV,
)


def _valid_r2_env() -> dict[str, str]:
    return {
        R2_ENDPOINT_ENV: "https://acct999.r2.cloudflarestorage.com",
        R2_ACCESS_KEY_ENV: "my-access-key-id",
        R2_SECRET_KEY_ENV: "my-top-secret-key",
        R2_BUCKET_ENV: "dad-fishing-media",
    }


def test_format_media_storage_status_live_r2_and_local_fallback(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"

    live_r2 = format_media_storage_status(
        live_db,
        live_db_path=live_db,
        local_media_dir=local_media,
        environ=_valid_r2_env(),
        allow_dotenv=False,
    )
    assert "Cloudflare R2" in live_r2
    assert "dad-fishing-media" in live_r2
    assert "my-access-key-id" not in live_r2
    assert "my-top-secret-key" not in live_r2

    live_fallback = format_media_storage_status(
        live_db,
        live_db_path=live_db,
        local_media_dir=local_media,
        environ={},
        allow_dotenv=False,
    )
    assert "Local Disk" in live_fallback
    assert "Cloudflare R2" not in live_fallback


def test_format_media_storage_status_test_and_demo_mask_r2(tmp_path: Path) -> None:
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    demo_db = demo_dir / "demo_visitor1.db"
    local_media = tmp_path / "media_local"

    test_label = format_media_storage_status(
        test_db,
        live_db_path=live_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        environ=_valid_r2_env(),
        allow_dotenv=False,
    )
    assert "Local Disk" in test_label
    assert "dad-fishing-media" not in test_label

    demo_label = format_media_storage_status(
        demo_db,
        live_db_path=live_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        environ=_valid_r2_env(),
        allow_dotenv=False,
        is_demo_mode=True,
    )
    assert "Isolated Demo Sandbox" in demo_label
    assert "dad-fishing-media" not in demo_label
    assert "my-top-secret-key" not in demo_label