"""Headless FastAPI TestClient suite for Phase 8 (Private Catch Photos Proxy & Conditions / Lakes)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

from botocore.exceptions import BotoCoreError
from fastapi.testclient import TestClient
from PIL import Image

from src.api.app import app as default_app
from src.api.app import create_app
from src.api.session_store import (
    DEMO_SESSION_COOKIE_NAME,
    ENV_MODE_COOKIE_NAME,
    VisitorSessionStore,
)
from src.database.db import get_all_lake_locations, init_db
from src.utils.auth import AuthConfig, hash_passphrase
from src.utils.media import (
    MAX_UPLOAD_BYTES,
    R2_ACCESS_KEY_ENV,
    R2_BUCKET_ENV,
    R2_ENDPOINT_ENV,
    R2_SECRET_KEY_ENV,
    upload_catch_photo,
)
from src.utils.weather import clear_weather_cache


class _FakeJsonResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeJsonResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class _FailingS3Client:
    def put_object(self, **_kwargs: Any) -> None:
        raise BotoCoreError()

    def get_object(self, **_kwargs: Any) -> Any:
        raise BotoCoreError()

    def delete_object(self, **_kwargs: Any) -> None:
        raise BotoCoreError()


def _make_image_bytes(
    *,
    fmt: str = "JPEG",
    size: tuple[int, int] = (320, 240),
    color: tuple[int, int, int] = (30, 130, 90),
    with_exif: bool = False,
) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = BytesIO()
    if with_exif and fmt == "JPEG":
        exif = img.getexif()
        exif[271] = "Apple"  # Make tag
        exif[272] = "iPhone 17e"  # Model tag
        img.save(buf, format=fmt, exif=exif.tobytes())
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def _build_api(
    tmp_path: Path,
    *,
    public_demo_enabled: bool = False,
    pin_hash: str | None = None,
    weather_opener: Any = None,
    media_s3_client: Any = None,
    now_box: list[datetime] | None = None,
):
    live_db = tmp_path / "fishing.db"
    test_db = tmp_path / "fishing_test.db"
    demo_dir = tmp_path / "demo_sessions"
    local_media = tmp_path / "media_local"

    api = create_app(
        live_db_path=live_db,
        test_db_path=test_db,
        demo_dir=demo_dir,
        local_media_dir=local_media,
        session_store=VisitorSessionStore(),
        auth_config_loader=lambda: AuthConfig(
            public_demo_enabled=public_demo_enabled,
            pin_hash=pin_hash,
        ),
        weather_opener=weather_opener,
        media_s3_client=media_s3_client,
        now_provider=(lambda: now_box[0]) if now_box is not None else None,
        demo_session_count=1,
        demo_rng_seed=8,
    )
    return api, live_db, test_db, demo_dir, local_media


def test_photo_upload_processing_caching_limits_and_storage_errors(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Verify WebP conversion, EXIF stripping, ETag/304 headers, 400/413/404, and 503 R2 failure."""
    api, _, _, _, _ = _build_api(tmp_path)

    with TestClient(api) as client:
        # 1. Valid oversized-dimension JPEG with EXIF metadata -> 201 WebP <=1280 px, EXIF stripped
        raw_jpeg = _make_image_bytes(fmt="JPEG", size=(2000, 1000), with_exif=True)
        up_res = client.post(
            "/api/photos",
            files={"file": ("carp.jpg", raw_jpeg, "image/jpeg")},
        )
        assert up_res.status_code == 201
        body = up_res.json()
        photo_key = body["photo_key"]
        assert photo_key.startswith("live/catches/")
        assert photo_key.endswith(".webp")
        assert body["url"] == f"/api/photos/{photo_key}"
        assert body["content_type"] == "image/webp"

        # 2. Private GET streams WebP with strict private caching & ETag headers
        get_res = client.get(body["url"])
        assert get_res.status_code == 200
        assert get_res.headers["content-type"] == "image/webp"
        assert get_res.headers["cache-control"] == "private, max-age=3600"
        assert get_res.headers["vary"] == "Cookie"
        assert get_res.headers["x-content-type-options"] == "nosniff"
        etag = get_res.headers["etag"]
        assert etag.startswith('"') and etag.endswith('"')

        with Image.open(BytesIO(get_res.content)) as stored_img:
            assert stored_img.format == "WEBP"
            assert max(stored_img.size) == 1280
            assert len(stored_img.getexif()) == 0

        # 3. Conditional If-None-Match -> 304 Not Modified (both strong & weak forms)
        not_mod = client.get(body["url"], headers={"If-None-Match": etag})
        assert not_mod.status_code == 304
        assert not_mod.content == b""
        assert not_mod.headers["etag"] == etag

        not_mod_weak = client.get(body["url"], headers={"If-None-Match": f"W/{etag}"})
        assert not_mod_weak.status_code == 304

        # 4. Missing photo -> 404
        assert client.get("/api/photos/live/catches/does-not-exist.webp").status_code == 404

        # 5. Empty or corrupt payloads -> 400
        empty_res = client.post(
            "/api/photos",
            files={"file": ("empty.jpg", b"", "image/jpeg")},
        )
        assert empty_res.status_code == 400

        corrupt_res = client.post(
            "/api/photos",
            files={"file": ("broken.jpg", b"not-a-real-image", "image/jpeg")},
        )
        assert corrupt_res.status_code == 400

        # 6. >10 MB payload aborts while streaming -> 413 Content Too Large
        oversized = b"\x00" * (MAX_UPLOAD_BYTES + 1024)
        too_big = client.post(
            "/api/photos",
            files={"file": ("huge.jpg", oversized, "image/jpeg")},
        )
        assert too_big.status_code == 413
        assert "10 MB" in too_big.json()["detail"]

    # 7. Storage backend outage (R2 MediaStorageError) -> 503 Service Unavailable
    monkeypatch.setenv(R2_ENDPOINT_ENV, "https://fake.r2.cloudflarestorage.com")
    monkeypatch.setenv(R2_ACCESS_KEY_ENV, "test-key")
    monkeypatch.setenv(R2_SECRET_KEY_ENV, "test-secret")
    monkeypatch.setenv(R2_BUCKET_ENV, "test-bucket")

    failing_api, _, _, _, _ = _build_api(tmp_path / "r2_fail", media_s3_client=_FailingS3Client())
    with TestClient(failing_api) as client:
        fail_res = client.post(
            "/api/photos",
            files={"file": ("carp.png", _make_image_bytes(fmt="PNG"), "image/png")},
        )
        assert fail_res.status_code == 503
        assert "detail" in fail_res.json()


def test_photo_delete_attached_guard_missing_and_demo_quota(tmp_path: Path) -> None:
    """Verify 409 attached-photo guard, 404 missing delete, Demo 5-photo 429 cap, and cookie preservation."""
    # --- Live Mode: attached vs unattached delete ---
    live_api, _, _, _, _ = _build_api(tmp_path / "live_case", public_demo_enabled=False)
    png_bytes = _make_image_bytes(fmt="PNG", size=(200, 150))

    with TestClient(live_api) as client:
        session = client.post(
            "/api/sessions",
            json={
                "lake_name": "Pit 2",
                "starting_swim": "The Point",
                "start_time": "2026-06-10T18:00",
            },
        ).json()

        attached_key = client.post(
            "/api/photos",
            files={"file": ("attached.png", png_bytes, "image/png")},
        ).json()["photo_key"]
        unattached_key = client.post(
            "/api/photos",
            files={"file": ("draft.png", png_bytes, "image/png")},
        ).json()["photo_key"]

        catch_res = client.post(
            "/api/catches",
            json={
                "session_id": session["id"],
                "swim_name": "The Point",
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 13600,
                "caught_at": "2026-06-10T20:00",
                "photo_key": attached_key,
            },
        )
        assert catch_res.status_code == 201

        # Deleting a photo still attached to a catch -> 409 Conflict (image stays intact)
        conflict = client.delete(f"/api/photos/{attached_key}")
        assert conflict.status_code == 409
        assert client.get(f"/api/photos/{attached_key}").status_code == 200

        # Deleting an unattached photo -> 200, then subsequent DELETE/GET -> 404
        deleted = client.delete(f"/api/photos/{unattached_key}")
        assert deleted.status_code == 200
        assert deleted.json() == {"photo_key": unattached_key, "deleted": True}
        assert client.delete(f"/api/photos/{unattached_key}").status_code == 404
        assert client.get(f"/api/photos/{unattached_key}").status_code == 404

    # --- Public Demo Mode: 5-photo per-sandbox cap + cookie preserved on binary GET ---
    pin_hash = hash_passphrase("demo-photos-pass", iterations=1000)
    demo_api, _, _, _, _ = _build_api(
        tmp_path / "demo_case",
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )

    with TestClient(demo_api) as visitor:
        uploaded_keys: list[str] = []
        for idx in range(5):
            res = visitor.post(
                "/api/photos",
                files={"file": (f"demo_{idx}.png", png_bytes, "image/png")},
            )
            assert res.status_code == 201
            key = res.json()["photo_key"]
            assert key.startswith("demo/")
            uploaded_keys.append(key)

        # 6th photo exceeds 5-photo Demo sandbox cap -> 429
        sixth = visitor.post(
            "/api/photos",
            files={"file": ("demo_6.png", png_bytes, "image/png")},
        )
        assert sixth.status_code == 429

        # Binary GET in Demo Mode preserves refreshed HttpOnly fishing_demo_sid Set-Cookie
        get_demo = visitor.get(f"/api/photos/{uploaded_keys[0]}")
        assert get_demo.status_code == 200
        assert DEMO_SESSION_COOKIE_NAME in get_demo.headers.get("set-cookie", "")

        # Deleting an unattached Demo photo frees a slot for a new upload
        assert visitor.delete(f"/api/photos/{uploaded_keys[0]}").status_code == 200
        retry = visitor.post(
            "/api/photos",
            files={"file": ("demo_replacement.png", png_bytes, "image/png")},
        )
        assert retry.status_code == 201


def test_photo_security_path_traversal_and_cross_env_isolation(tmp_path: Path) -> None:
    """Prove path traversal is rejected (400) and Demo/Test/Live cannot read or delete each other's photos (403)."""
    pin_hash = hash_passphrase("owner-photo-secret", iterations=1000)
    api, live_db, test_db, demo_dir, local_media = _build_api(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
    )
    init_db(live_db, force=True)
    init_db(test_db, force=True)

    jpeg_bytes = _make_image_bytes(fmt="JPEG")
    media_kwargs = {
        "live_db_path": live_db,
        "demo_dir": demo_dir,
        "local_media_dir": local_media,
    }
    live_key = upload_catch_photo(jpeg_bytes, db_path=live_db, **media_kwargs)
    test_key = upload_catch_photo(jpeg_bytes, db_path=test_db, **media_kwargs)
    assert live_key.startswith("live/catches/")
    assert test_key.startswith("test/catches/")

    with (
        TestClient(api) as visitor_a,
        TestClient(api) as visitor_b,
        TestClient(api) as owner,
    ):
        # Visitor A and Visitor B upload photos into their own isolated Demo sandboxes
        demo_a_key = visitor_a.post(
            "/api/photos",
            files={"file": ("a.jpg", jpeg_bytes, "image/jpeg")},
        ).json()["photo_key"]
        demo_b_key = visitor_b.post(
            "/api/photos",
            files={"file": ("b.jpg", jpeg_bytes, "image/jpeg")},
        ).json()["photo_key"]
        assert demo_a_key != demo_b_key

        # Path traversal & backslash attacks -> 400
        for unsafe_key in (
            "..%2Fsecret.webp",
            "live%2F..%2Fsecret.webp",
            "live%5Ccatches%5Cevil.webp",
        ):
            assert visitor_a.get(f"/api/photos/{unsafe_key}").status_code == 400
            assert visitor_a.delete(f"/api/photos/{unsafe_key}").status_code == 400

        # Demo Visitor A CANNOT fetch or delete Live, Test, or Demo Visitor B photos -> 403
        for forbidden_key in (live_key, test_key, demo_b_key):
            assert visitor_a.get(f"/api/photos/{forbidden_key}").status_code == 403
            assert visitor_a.delete(f"/api/photos/{forbidden_key}").status_code == 403

        # Demo Visitor A CAN fetch their own Demo photo -> 200
        assert visitor_a.get(f"/api/photos/{demo_a_key}").status_code == 200

        # Unlock Owner into Live Mode -> CAN fetch Live photo, CANNOT access Test or Demo photos -> 403
        unlock_res = owner.post("/api/auth/unlock", json={"passphrase": "owner-photo-secret"})
        assert unlock_res.status_code == 200
        assert owner.get(f"/api/photos/{live_key}").status_code == 200
        for forbidden_in_live in (test_key, demo_a_key):
            assert owner.get(f"/api/photos/{forbidden_in_live}").status_code == 403
            assert owner.delete(f"/api/photos/{forbidden_in_live}").status_code == 403

        # Switch Owner to Test Mode -> CAN fetch Test photo, CANNOT access Live or Demo photos -> 403
        owner.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        assert owner.get(f"/api/photos/{test_key}").status_code == 200
        for forbidden_in_test in (live_key, demo_a_key):
            assert owner.get(f"/api/photos/{forbidden_in_test}").status_code == 403
            assert owner.delete(f"/api/photos/{forbidden_in_test}").status_code == 403


def test_lake_locations_crud_postcode_mocking_and_demo_isolation(tmp_path: Path) -> None:
    """Verify lake list merging, mocked postcodes.io (200/400/503), manual rounding, delete, and Demo isolation."""
    postcode_mode = ["ok"]

    def _fake_postcode_opener(req: Any, timeout: float = 0.0) -> _FakeJsonResponse:
        url = req.full_url
        assert "postcodes.io" in url
        if postcode_mode[0] == "offline":
            raise TimeoutError("simulated postcodes.io outage")
        if postcode_mode[0] == "not_found":
            return _FakeJsonResponse({"status": 404, "error": "Postcode not found"})
        return _FakeJsonResponse(
            {
                "status": 200,
                "result": {
                    "outcode": "MK7",
                    "latitude": 52.03789,
                    "longitude": -0.71234,
                },
            }
        )

    api, live_db, _, _, _ = _build_api(
        tmp_path / "live_lakes",
        public_demo_enabled=False,
        weather_opener=_fake_postcode_opener,
    )

    with TestClient(api) as client:
        # Log a session at Pit 2 so it appears as an unconfigured known lake
        s_res = client.post(
            "/api/sessions",
            json={
                "lake_name": "Pit 2",
                "starting_swim": "The Point",
                "start_time": "2026-06-10T18:00",
            },
        )
        assert s_res.status_code == 201

        # Save manual coordinates for North Lake -> privacy-rounded to 2 decimal places
        manual_res = client.put(
            "/api/lakes/locations/manual",
            json={"lake": "North Lake", "latitude": 52.04321, "longitude": -0.75891},
        )
        assert manual_res.status_code == 200
        assert manual_res.json() == {"lake": "North Lake", "latitude": 52.04, "longitude": -0.76}

        # Invalid manual inputs (out-of-range / bool) -> 422
        assert (
            client.put(
                "/api/lakes/locations/manual",
                json={"lake": "Bad", "latitude": 95.0, "longitude": 0.0},
            ).status_code
            == 422
        )
        assert (
            client.put(
                "/api/lakes/locations/manual",
                json={"lake": "Bad", "latitude": True, "longitude": 0.0},
            ).status_code
            == 422
        )

        # GET /api/conditions/lakes merges configured + unconfigured lakes alphabetically
        lakes_res = client.get("/api/conditions/lakes")
        assert lakes_res.status_code == 200
        assert lakes_res.json() == {
            "lakes": [
                {"lake": "North Lake", "configured": True, "latitude": 52.04, "longitude": -0.76},
                {"lake": "Pit 2", "configured": False, "latitude": None, "longitude": None},
            ]
        }

        # PUT /api/lakes/locations/postcode -> resolves UK outward code & rounds to ~1.1 km
        pc_res = client.put(
            "/api/lakes/locations/postcode",
            json={"lake": "Pit 2", "postcode": "MK7"},
        )
        assert pc_res.status_code == 200
        assert pc_res.json() == {"lake": "Pit 2", "latitude": 52.04, "longitude": -0.71}

        # Invalid postcode format -> 400
        assert (
            client.put(
                "/api/lakes/locations/postcode",
                json={"lake": "Pit 2", "postcode": "INVALID12345"},
            ).status_code
            == 400
        )

        # Postcode not found -> 400
        postcode_mode[0] = "not_found"
        assert (
            client.put(
                "/api/lakes/locations/postcode",
                json={"lake": "Pit 2", "postcode": "MK7"},
            ).status_code
            == 400
        )

        # Offline / timed-out postcodes.io -> 503 Service Unavailable
        postcode_mode[0] = "offline"
        offline_res = client.put(
            "/api/lakes/locations/postcode",
            json={"lake": "Pit 2", "postcode": "MK7"},
        )
        assert offline_res.status_code == 503
        assert "manual" in offline_res.json()["detail"].lower()

        # DELETE /api/lakes/locations/{lake} (URL-encoded space + case-insensitive fallback + 404)
        del_pit2 = client.delete(f"/api/lakes/locations/{quote('Pit 2')}")
        assert del_pit2.status_code == 200
        assert del_pit2.json() == {"lake": "Pit 2", "deleted_rows": 1}
        assert client.delete(f"/api/lakes/locations/{quote('Pit 2')}").status_code == 404

        del_north_ci = client.delete(f"/api/lakes/locations/{quote('north lake')}")
        assert del_north_ci.status_code == 200
        assert del_north_ci.json() == {"lake": "North Lake", "deleted_rows": 1}

    # Demo Mode lake writes stay strictly inside the visitor's ephemeral Demo DB (never touching Live DB)
    demo_api, demo_live_db, _, _, _ = _build_api(
        tmp_path / "demo_lakes",
        public_demo_enabled=True,
        pin_hash=hash_passphrase("demo-lakes-pass", iterations=1000),
    )
    init_db(demo_live_db, force=True)
    with TestClient(demo_api) as visitor:
        saved = visitor.put(
            "/api/lakes/locations/manual",
            json={"lake": "Demo Secret Pool", "latitude": 51.501, "longitude": -0.123},
        )
        assert saved.status_code == 200
        assert saved.json() == {"lake": "Demo Secret Pool", "latitude": 51.5, "longitude": -0.12}
    assert get_all_lake_locations(db_path=demo_live_db) == []
    assert get_all_lake_locations(db_path=live_db) == []


def test_conditions_spawning_radar_slider_caching_offline_and_openapi(tmp_path: Path) -> None:
    """Verify -7..+7 single-call cached conditions, unconfigured 200, offline lunar fallback, and OpenAPI."""
    clear_weather_cache()
    base_now = datetime(2026, 5, 20, 12, 0, tzinfo=UTC)
    weather_calls = [0]
    offline_flag = [False]

    def _build_window_payload() -> dict[str, Any]:
        start_dt = base_now - timedelta(days=14)
        times: list[str] = []
        pressures: list[float] = []
        winds: list[float] = []
        wind_dirs: list[float] = []
        temps: list[float] = []
        for hr in range(22 * 24 + 12):
            cur = start_dt + timedelta(hours=hr)
            times.append(cur.strftime("%Y-%m-%dT%H:00"))
            # Gentle rising pressure around 1018 hPa, warm SW breeze, 18.5°C spring spell
            pressures.append(1016.0 + (hr % 24) * 0.25)
            winds.append(8.5)
            wind_dirs.append(225.0)
            temps.append(18.5)
        return {
            "hourly": {
                "time": times,
                "pressure_msl": pressures,
                "wind_speed_10m": winds,
                "wind_direction_10m": wind_dirs,
                "temperature_2m": temps,
            }
        }

    def _fake_weather_opener(_req: Any, timeout: float = 0.0) -> _FakeJsonResponse:
        weather_calls[0] += 1
        if offline_flag[0]:
            raise TimeoutError("simulated Open-Meteo outage")
        return _FakeJsonResponse(_build_window_payload())

    api, _, _, _, _ = _build_api(
        tmp_path,
        public_demo_enabled=False,
        weather_opener=_fake_weather_opener,
        now_box=[base_now],
    )

    with TestClient(api) as client:
        # 1. Unconfigured lake -> 200 OK with configured=false and null location/report
        unconf = client.get("/api/conditions", params={"lake": "Pit 2", "day_offset": 0})
        assert unconf.status_code == 200
        u_body = unconf.json()
        assert u_body["lake"] == "Pit 2"
        assert u_body["configured"] is False
        assert u_body["location"] is None
        assert u_body["report"] is None
        assert "Today" in u_body["day_label"]
        assert weather_calls[0] == 0

        # 2. Blank lake -> 400; out-of-range day_offset -> 422
        assert client.get("/api/conditions", params={"lake": "   "}).status_code == 400
        assert client.get("/api/conditions", params={"lake": "Pit 2", "day_offset": -8}).status_code == 422
        assert client.get("/api/conditions", params={"lake": "Pit 2", "day_offset": 8}).status_code == 422

        # 3. Configure Pit 2 and scrub across -7, 0, +7, and case-insensitive +2 -> 1 cached API call total
        assert (
            client.put(
                "/api/lakes/locations/manual",
                json={"lake": "Pit 2", "latitude": 52.04, "longitude": -0.76},
            ).status_code
            == 200
        )

        for lake_param, offset in (("Pit 2", 0), ("Pit 2", -7), ("Pit 2", 7), ("pit 2", 2)):
            res = client.get("/api/conditions", params={"lake": lake_param, "day_offset": offset})
            assert res.status_code == 200
            body = res.json()
            assert body["lake"] == "Pit 2"
            assert body["configured"] is True
            assert body["day_offset"] == offset
            assert body["location"] == {"lake": "Pit 2", "latitude": 52.04, "longitude": -0.76}
            report = body["report"]
            assert report["weather_available"] is True
            assert report["air_pressure_hpa"] is not None
            assert report["wind_direction"] == "SW"
            assert report["wind_speed_mph"] == 8.5
            assert report["temperature_c"] == 18.5
            assert 0.0 <= report["moon_illumination_pct"] <= 100.0
            assert report["moon_phase"]
            assert report["spawning"]["score"] is not None
            assert report["spawning"]["likelihood"] in ("Moderate", "High", "Peak")
            assert report["spawning"]["rolling_5d_temp_c"] == 18.5
            assert "no lake water-temperature sensor" in report["spawning"]["disclaimer"]

        assert weather_calls[0] == 1

        # 4. Offline Open-Meteo -> 200 OK with weather_available=false and offline lunar-only fallback
        clear_weather_cache()
        offline_flag[0] = True
        off_res = client.get("/api/conditions", params={"lake": "Pit 2", "day_offset": 0})
        assert off_res.status_code == 200
        off_body = off_res.json()
        assert off_body["configured"] is True
        off_report = off_body["report"]
        assert off_report["weather_available"] is False
        assert off_report["air_pressure_hpa"] is None
        assert off_report["temperature_c"] is None
        assert off_report["moon_phase"]
        assert off_report["spawning"]["likelihood"] == "Unavailable (Offline)"
        assert off_report["spawning"]["score"] is None
        assert off_report["spawning"]["rolling_5d_temp_c"] is None

    # 5. Verify full Phase 8 OpenAPI path & method contract on module-level app
    schema = default_app.openapi()
    paths = schema["paths"]
    assert "post" in paths["/api/photos"]
    assert "get" in paths["/api/photos/{photo_key}"]
    assert "delete" in paths["/api/photos/{photo_key}"]
    assert "get" in paths["/api/conditions/lakes"]
    assert "get" in paths["/api/conditions"]
    assert "put" in paths["/api/lakes/locations/postcode"]
    assert "put" in paths["/api/lakes/locations/manual"]
    assert "delete" in paths["/api/lakes/locations/{lake}"]
