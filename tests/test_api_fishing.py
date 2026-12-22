"""Headless FastAPI TestClient suite for Phase 7 (Sessions, Swim Stints, Catches & Tackle)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

from src.api.app import app as default_app
from src.api.app import create_app
from src.api.session_store import ENV_MODE_COOKIE_NAME, VisitorSessionStore
from src.database.db import init_db, upsert_lake_location
from src.utils.auth import AuthConfig, hash_passphrase
from src.utils.media import load_catch_photo, upload_catch_photo
from src.utils.weather import clear_weather_cache


class _FakeWeatherResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeWeatherResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _make_online_weather_opener(
    *,
    pressure_prev: float = 1010.0,
    pressure_now: float = 1014.5,
    temp_c: float = 17.5,
) -> Any:
    def _opener(_req: Any, timeout: float = 0.0) -> _FakeWeatherResponse:
        return _FakeWeatherResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T06:00", "2026-06-15T12:00"],
                    "pressure_msl": [pressure_prev, pressure_now],
                    "wind_speed_10m": [6.5, 11.0],
                    "wind_direction_10m": [225.0, 225.0],
                    "temperature_2m": [13.5, temp_c],
                }
            }
        )

    return _opener


def _offline_weather_opener(_req: Any, timeout: float = 0.0) -> Any:
    raise TimeoutError("simulated offline weather")


def _make_jpeg(color: tuple[int, int, int] = (20, 120, 80)) -> bytes:
    img = Image.new("RGB", (240, 180), color=color)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _build_api(
    tmp_path: Path,
    *,
    public_demo_enabled: bool = False,
    pin_hash: str | None = None,
    weather_opener: Any = None,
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
        now_provider=(lambda: now_box[0]) if now_box is not None else None,
        demo_session_count=1,
        demo_rng_seed=7,
    )
    return api, live_db, test_db, demo_dir, local_media


def test_sessions_active_lifecycle_pagination_and_partial_patch(tmp_path: Path) -> None:
    """Verify active-null, create/auto-close, detail hydration, partial PATCH, idempotent end, and pagination."""
    clear_weather_cache()
    api, _, _, _, _ = _build_api(
        tmp_path,
        weather_opener=_offline_weather_opener,
        now_box=[datetime(2026, 6, 15, 18, 0, tzinfo=UTC)],
    )

    with TestClient(api) as client:
        # 1. Idle state -> 200 OK with null (no noisy 404 on mobile cold start)
        idle_res = client.get("/api/sessions/active")
        assert idle_res.status_code == 200
        assert idle_res.json() is None

        # 2. Start Session 1 -> 201 Created with initial stint
        s1_res = client.post(
            "/api/sessions",
            json={
                "lake_name": "Pit 2",
                "starting_swim": "The Point",
                "start_time": "2026-06-10T18:00",
                "notes": "Overnighter",
            },
        )
        assert s1_res.status_code == 201
        s1 = s1_res.json()
        assert s1["lake_name"] == "Pit 2"
        assert s1["active_stint"]["swim_name"] == "The Point"
        assert len(s1["stints"]) == 1
        assert s1["catches"] == []

        # Log a catch in Session 1 with a photo_key so summary projections populate
        c1_res = client.post(
            "/api/catches",
            json={
                "session_id": s1["id"],
                "swim_name": "The Point",
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 14500,
                "caught_at": "2026-06-10T22:15",
                "photo_key": "live/catches/sample1.webp",
            },
        )
        assert c1_res.status_code == 201

        # 3. Start Session 2 -> auto-closes Session 1
        s2_res = client.post(
            "/api/sessions",
            json={
                "lake_name": "North Lake",
                "starting_swim": "Sandbar",
                "start_time": "2026-06-15T06:00",
            },
        )
        assert s2_res.status_code == 201
        s2 = s2_res.json()

        # Verify Session 1 is now closed and active returns Session 2
        s1_detail = client.get(f"/api/sessions/{s1['id']}")
        assert s1_detail.status_code == 200
        assert s1_detail.json()["end_time"] == "2026-06-15T06:00"
        assert s1_detail.json()["active_stint"] is None
        assert len(s1_detail.json()["catches"]) == 1

        active = client.get("/api/sessions/active")
        assert active.status_code == 200
        assert active.json()["id"] == s2["id"]
        assert active.json()["active_stint"]["swim_name"] == "Sandbar"

        # 4. Partial PATCH preserves omitted fields, supports explicit null reopen, validates end < start
        patch_notes = client.patch(
            f"/api/sessions/{s1['id']}",
            json={"notes": "Updated notes only"},
        )
        assert patch_notes.status_code == 200
        assert patch_notes.json()["lake_name"] == "Pit 2"
        assert patch_notes.json()["end_time"] == "2026-06-15T06:00"
        assert patch_notes.json()["notes"] == "Updated notes only"

        bad_end = client.patch(
            f"/api/sessions/{s1['id']}",
            json={"end_time": "2026-06-09T12:00"},
        )
        assert bad_end.status_code == 400

        bad_lake_null = client.patch(
            f"/api/sessions/{s1['id']}",
            json={"lake_name": None},
        )
        assert bad_lake_null.status_code == 400

        reopened = client.patch(
            f"/api/sessions/{s1['id']}",
            json={"end_time": None},
        )
        assert reopened.status_code == 200
        assert reopened.json()["end_time"] is None

        # Re-close Session 1 with explicit timestamp, then verify idempotent repeat end
        end_bad = client.post(
            f"/api/sessions/{s1['id']}/end",
            json={"end_time": "2026-06-01T00:00"},
        )
        assert end_bad.status_code == 400

        end_ok = client.post(
            f"/api/sessions/{s1['id']}/end",
            json={"end_time": "2026-06-11T10:00"},
        )
        assert end_ok.status_code == 200
        assert end_ok.json()["end_time"] == "2026-06-11T10:00"

        end_repeat = client.post(
            f"/api/sessions/{s1['id']}/end",
            json={"end_time": "2026-06-12T10:00"},
        )
        assert end_repeat.status_code == 200
        assert end_repeat.json()["end_time"] == "2026-06-11T10:00"

        # Missing session IDs -> 404
        assert client.get("/api/sessions/99999").status_code == 404
        assert client.patch("/api/sessions/99999", json={"notes": "x"}).status_code == 404
        assert client.post("/api/sessions/99999/end").status_code == 404

        # 5. Paginated GET /api/sessions + enriched projections + lake filter
        page1 = client.get("/api/sessions", params={"limit": 1, "offset": 0})
        assert page1.status_code == 200
        p1 = page1.json()
        assert p1["total"] == 2
        assert p1["limit"] == 1
        assert p1["offset"] == 0
        assert p1["has_more"] is True
        assert p1["items"][0]["id"] == s2["id"]
        assert p1["items"][0]["pb_weight_grams"] is None
        assert p1["items"][0]["swims_fished"] == 1

        page2 = client.get("/api/sessions", params={"limit": 1, "offset": 1})
        assert page2.status_code == 200
        p2 = page2.json()
        assert p2["has_more"] is False
        assert p2["items"][0]["id"] == s1["id"]
        assert p2["items"][0]["total_catches"] == 1
        assert p2["items"][0]["mirror_count"] == 1
        assert p2["items"][0]["pb_weight_grams"] == 14500
        assert p2["items"][0]["photo_count"] == 1

        filtered = client.get("/api/sessions", params={"lake_name": "pit 2"})
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["items"][0]["id"] == s1["id"]


def test_swim_stints_switch_patch_and_cascade_delete_with_photo_cleanup(tmp_path: Path) -> None:
    """Verify swim switch, ended-session guard, partial stint PATCH, active-stint reopen, and photo cascade."""
    clear_weather_cache()
    api, live_db, _, _, local_media = _build_api(
        tmp_path,
        weather_opener=_offline_weather_opener,
    )
    media_kwargs = {"live_db_path": live_db, "local_media_dir": local_media}

    with TestClient(api) as client:
        s1 = client.post(
            "/api/sessions",
            json={
                "lake_name": "Pit 2",
                "starting_swim": "The Point",
                "start_time": "2026-06-15T08:00",
            },
        ).json()
        sid = s1["id"]
        stint1_id = s1["active_stint"]["id"]

        # Switch earlier than start -> 400
        bad_switch = client.post(
            f"/api/sessions/{sid}/stints/switch",
            json={"new_swim_name": "Willows", "switched_at": "2026-06-15T07:00"},
        )
        assert bad_switch.status_code == 400

        # Valid switch -> 201
        sw = client.post(
            f"/api/sessions/{sid}/stints/switch",
            json={"new_swim_name": "Willows", "switched_at": "2026-06-15T12:00"},
        )
        assert sw.status_code == 201
        stint2 = sw.json()
        assert stint2["swim_name"] == "Willows"
        assert stint2["ended_at"] is None

        # Partial stint PATCH (rename only preserves started_at/ended_at)
        renamed = client.patch(
            f"/api/stints/{stint2['id']}",
            json={"swim_name": "Far Willows"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["swim_name"] == "Far Willows"
        assert renamed.json()["started_at"] == "2026-06-15T12:00"
        assert renamed.json()["ended_at"] is None

        # Invalid ended_at < started_at -> 400
        assert (
            client.patch(
                f"/api/stints/{stint2['id']}",
                json={"ended_at": "2026-06-15T11:00"},
            ).status_code
            == 400
        )

        # Upload real local-disk photos for both stints and attach to catches
        key_point = upload_catch_photo(_make_jpeg((10, 60, 120)), db_path=live_db, **media_kwargs)
        key_willow = upload_catch_photo(_make_jpeg((120, 60, 10)), db_path=live_db, **media_kwargs)

        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": sid,
                    "swim_name": "The Point",
                    "swim_stint_id": stint1_id,
                    "carp_type": "Common",
                    "rod": "Left",
                    "weight_grams": 10200,
                    "caught_at": "2026-06-15T09:30",
                    "photo_key": key_point,
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": sid,
                    "swim_name": "Far Willows",
                    "swim_stint_id": stint2["id"],
                    "carp_type": "Mirror",
                    "rod": "Middle",
                    "weight_grams": 13400,
                    "caught_at": "2026-06-15T13:00",
                    "photo_key": key_willow,
                },
            ).status_code
            == 201
        )

        # Delete active stint -> deletes catch + photo & reopens The Point!
        del_stint = client.delete(f"/api/stints/{stint2['id']}")
        assert del_stint.status_code == 200
        ds = del_stint.json()
        assert ds["was_active"] is True
        assert ds["catches_deleted"] == 1
        assert ds["deleted_photos"] == 1
        assert ds["reopened_previous_stint"]["id"] == stint1_id
        assert ds["reopened_previous_stint"]["ended_at"] is None
        assert load_catch_photo(key_willow, db_path=live_db, **media_kwargs) is None
        assert load_catch_photo(key_point, db_path=live_db, **media_kwargs) is not None

        # Active session now shows The Point open again
        active_after = client.get("/api/sessions/active").json()
        assert active_after["active_stint"]["id"] == stint1_id

        # End session, then verify switching on ended session -> 400
        assert client.post(f"/api/sessions/{sid}/end", json={"end_time": "2026-06-15T18:00"}).status_code == 200
        assert (
            client.post(
                f"/api/sessions/{sid}/stints/switch",
                json={"new_swim_name": "Bay", "switched_at": "2026-06-15T19:00"},
            ).status_code
            == 400
        )

        # Delete entire session -> cascades remaining stint + catch + photo
        del_sess = client.delete(f"/api/sessions/{sid}")
        assert del_sess.status_code == 200
        dse = del_sess.json()
        assert dse["sessions_deleted"] == 1
        assert dse["swim_stints_deleted"] == 1
        assert dse["catches_deleted"] == 1
        assert dse["deleted_photos"] == 1
        assert load_catch_photo(key_point, db_path=live_db, **media_kwargs) is None

        # Missing stint / session -> 404
        assert client.post("/api/sessions/99999/stints/switch", json={"new_swim_name": "Bay"}).status_code == 404
        assert client.patch("/api/stints/99999", json={"swim_name": "X"}).status_code == 404
        assert client.delete("/api/stints/99999").status_code == 404
        assert client.delete("/api/sessions/99999").status_code == 404


def test_catches_create_weather_enrichment_stint_mismatch_and_confirm_stint(tmp_path: Path) -> None:
    """Verify lake derivation, weather/moon enrichment, offline fallback, stint mismatch, and confirm_stint_id."""
    clear_weather_cache()
    api, live_db, _, _, _ = _build_api(
        tmp_path,
        weather_opener=_make_online_weather_opener(),
        now_box=[datetime(2026, 6, 15, 12, 30, tzinfo=UTC)],
    )
    init_db(live_db, force=True)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=live_db)

    with TestClient(api) as client:
        s1 = client.post(
            "/api/sessions",
            json={
                "lake_name": "Pit 2",
                "starting_swim": "The Point",
                "start_time": "2026-06-15T08:00",
            },
        ).json()
        sid = s1["id"]
        stint1_id = s1["active_stint"]["id"]
        stint2 = client.post(
            f"/api/sessions/{sid}/stints/switch",
            json={"new_swim_name": "Willows", "switched_at": "2026-06-15T11:00"},
        ).json()

        # 1. Create omitting lake_name -> auto-derived from session + mocked weather populated
        created = client.post(
            "/api/catches",
            json={
                "session_id": sid,
                "swim_name": "Willows",
                "swim_stint_id": stint2["id"],
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 13608,
                "caught_at": "2026-06-15T12:00",
                "bait": "Mainline Cell 15mm",
                "rig": "Spinner Rig",
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["notices"] == []
        assert body["stint_mismatch"] is None
        assert body["catch"]["lake_name"] == "Pit 2"
        assert body["catch"]["air_pressure_hpa"] == 1014.5
        assert body["catch"]["pressure_trend"] == "Rising"
        assert body["catch"]["temperature_c"] == 17.5
        assert body["catch"]["moonrise_at"] is not None

        # 2. Missing session -> 404; mismatched lake_name -> 400; bool weight -> 422
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": 99999,
                    "swim_name": "Point",
                    "carp_type": "Mirror",
                    "rod": "Left",
                    "weight_grams": 10000,
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": sid,
                    "lake_name": "Wrong Lake",
                    "swim_name": "Willows",
                    "carp_type": "Mirror",
                    "rod": "Left",
                    "weight_grams": 10000,
                },
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": sid,
                    "swim_name": "Willows",
                    "carp_type": "Mirror",
                    "rod": "Left",
                    "weight_grams": True,
                },
            ).status_code
            == 422
        )

        # 3. Backdated catch during earlier stint -> saves immediately & returns stint_mismatch
        backdated = client.post(
            "/api/catches",
            json={
                "session_id": sid,
                "swim_name": "Willows",
                "swim_stint_id": stint2["id"],
                "carp_type": "Common",
                "rod": "Middle",
                "weight_grams": 11200,
                "caught_at": "2026-06-15T09:30",
            },
        )
        assert backdated.status_code == 201
        b_body = backdated.json()
        assert b_body["stint_mismatch"] is not None
        assert b_body["stint_mismatch"]["id"] == stint1_id
        assert b_body["stint_mismatch"]["swim_name"] == "The Point"

        # 4. Upfront confirm_stint_id (without needing swim_name) assigns directly with zero mismatch
        confirmed = client.post(
            "/api/catches",
            json={
                "session_id": sid,
                "carp_type": "Mirror",
                "rod": "Right",
                "weight_grams": 9900,
                "caught_at": "2026-06-15T09:45",
                "confirm_stint_id": stint1_id,
            },
        )
        assert confirmed.status_code == 201
        c_body = confirmed.json()
        assert c_body["stint_mismatch"] is None
        assert c_body["catch"]["swim_stint_id"] == stint1_id
        assert c_body["catch"]["swim_name"] == "The Point"

        # 5. Cross-session swim_stint_id / confirm_stint_id rejected with 400
        s2 = client.post(
            "/api/sessions",
            json={"lake_name": "Other Lake", "starting_swim": "Bay", "start_time": "2026-06-16T08:00"},
        ).json()
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": s2["id"],
                    "swim_name": "Bay",
                    "swim_stint_id": stint1_id,
                    "carp_type": "Mirror",
                    "rod": "Left",
                    "weight_grams": 10000,
                },
            ).status_code
            == 400
        )

    # 6. Offline weather opener still saves catch cleanly with a non-blocking notice
    clear_weather_cache()
    offline_api, offline_db, _, _, _ = _build_api(
        tmp_path / "offline",
        weather_opener=_offline_weather_opener,
        now_box=[datetime(2026, 6, 15, 12, 30, tzinfo=UTC)],
    )
    init_db(offline_db, force=True)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=offline_db)
    with TestClient(offline_api) as offline_client:
        os1 = offline_client.post(
            "/api/sessions",
            json={"lake_name": "Pit 2", "starting_swim": "Point", "start_time": "2026-06-15T08:00"},
        ).json()
        res = offline_client.post(
            "/api/catches",
            json={
                "session_id": os1["id"],
                "swim_name": "Point",
                "carp_type": "Common",
                "rod": "Left",
                "weight_grams": 9500,
                "caught_at": "2026-06-15T12:00",
            },
        )
        assert res.status_code == 201
        assert res.json()["catch"]["air_pressure_hpa"] is None
        assert any("offline" in n.lower() for n in res.json()["notices"])


def test_catches_partial_patch_sentinel_preservation_reassignment_and_photo_cleanup(
    tmp_path: Path,
) -> None:
    """Verify sentinel partial PATCH, explicit null clearing, stint auto-sync, weather recalc, and photo cleanup."""
    clear_weather_cache()
    api, live_db, _, _, local_media = _build_api(
        tmp_path,
        weather_opener=_make_online_weather_opener(),
        now_box=[datetime(2026, 6, 15, 12, 30, tzinfo=UTC)],
    )
    init_db(live_db, force=True)
    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=live_db)
    media_kwargs = {"live_db_path": live_db, "local_media_dir": local_media}

    photo1 = upload_catch_photo(_make_jpeg((20, 100, 40)), db_path=live_db, **media_kwargs)
    photo2 = upload_catch_photo(_make_jpeg((100, 20, 40)), db_path=live_db, **media_kwargs)
    photo3 = upload_catch_photo(_make_jpeg((40, 20, 140)), db_path=live_db, **media_kwargs)

    with TestClient(api) as client:
        s1 = client.post(
            "/api/sessions",
            json={"lake_name": "Pit 2", "starting_swim": "The Point", "start_time": "2026-06-15T08:00"},
        ).json()
        sid = s1["id"]
        stint1_id = s1["active_stint"]["id"]
        stint2 = client.post(
            f"/api/sessions/{sid}/stints/switch",
            json={"new_swim_name": "Willows", "switched_at": "2026-06-15T11:00"},
        ).json()
        s_other = client.post(
            "/api/sessions",
            json={"lake_name": "North Lake", "starting_swim": "Bay", "start_time": "2026-06-16T08:00"},
        ).json()
        other_stint_id = s_other["active_stint"]["id"]

        created = client.post(
            "/api/catches",
            json={
                "session_id": sid,
                "swim_name": "Willows",
                "swim_stint_id": stint2["id"],
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 12000,
                "caught_at": "2026-06-15T12:00",
                "description": "Apple slice",
                "notes": "Margin spot",
                "bait": "Cell Boilie",
                "rig": "Ronnie Rig",
                "photo_key": photo1,
            },
        ).json()
        cid = created["catch"]["id"]

        # 1. Partial PATCH updating only weight_grams -> preserves tackle, weather, moon, photo
        p_weight = client.patch(f"/api/catches/{cid}", json={"weight_grams": 12750})
        assert p_weight.status_code == 200
        pw = p_weight.json()
        assert pw["catch"]["weight_grams"] == 12750
        assert pw["catch"]["bait"] == "Cell Boilie"
        assert pw["catch"]["rig"] == "Ronnie Rig"
        assert pw["catch"]["description"] == "Apple slice"
        assert pw["catch"]["air_pressure_hpa"] == 1014.5
        assert pw["catch"]["photo_key"] == photo1
        assert pw["deleted_photos"] == 0

        # 2. Explicit null clears bait & rig while keeping weather & photo untouched
        p_clear_tackle = client.patch(
            f"/api/catches/{cid}",
            json={"bait": None, "rig": None},
        )
        assert p_clear_tackle.status_code == 200
        assert p_clear_tackle.json()["catch"]["bait"] is None
        assert p_clear_tackle.json()["catch"]["rig"] is None
        assert p_clear_tackle.json()["catch"]["air_pressure_hpa"] == 1014.5
        assert p_clear_tackle.json()["catch"]["photo_key"] == photo1

        # 3. Single-field swim_stint_id reassignment auto-syncs swim_name; cross-session stint -> 400
        assert (
            client.patch(f"/api/catches/{cid}", json={"swim_stint_id": other_stint_id}).status_code
            == 400
        )
        p_stint = client.patch(
            f"/api/catches/{cid}",
            json={"caught_at": "2026-06-15T09:15", "swim_stint_id": stint1_id},
        )
        assert p_stint.status_code == 200
        assert p_stint.json()["catch"]["swim_stint_id"] == stint1_id
        assert p_stint.json()["catch"]["swim_name"] == "The Point"
        assert p_stint.json()["stint_mismatch"] is None

        # 4. Replace photo_key -> deletes photo1 post-commit; conflict with remove_photo=True -> 400
        assert (
            client.patch(
                f"/api/catches/{cid}",
                json={"photo_key": photo2, "remove_photo": True},
            ).status_code
            == 400
        )
        p_replace = client.patch(f"/api/catches/{cid}", json={"photo_key": photo2})
        assert p_replace.status_code == 200
        assert p_replace.json()["catch"]["photo_key"] == photo2
        assert p_replace.json()["deleted_photos"] == 1
        assert load_catch_photo(photo1, db_path=live_db, **media_kwargs) is None
        assert load_catch_photo(photo2, db_path=live_db, **media_kwargs) is not None

        # 5. remove_photo=True clears photo2; explicit photo_key=null clears photo3
        p_remove = client.patch(f"/api/catches/{cid}", json={"remove_photo": True})
        assert p_remove.status_code == 200
        assert p_remove.json()["catch"]["photo_key"] is None
        assert p_remove.json()["deleted_photos"] == 1
        assert load_catch_photo(photo2, db_path=live_db, **media_kwargs) is None

        assert client.patch(f"/api/catches/{cid}", json={"photo_key": photo3}).status_code == 200
        p_null_photo = client.patch(f"/api/catches/{cid}", json={"photo_key": None})
        assert p_null_photo.status_code == 200
        assert p_null_photo.json()["catch"]["photo_key"] is None
        assert p_null_photo.json()["deleted_photos"] == 1
        assert load_catch_photo(photo3, db_path=live_db, **media_kwargs) is None

        # 6. Attach fresh photo and DELETE catch -> post-commit photo cleanup
        photo4 = upload_catch_photo(_make_jpeg((180, 120, 20)), db_path=live_db, **media_kwargs)
        assert client.patch(f"/api/catches/{cid}", json={"photo_key": photo4}).status_code == 200
        del_res = client.delete(f"/api/catches/{cid}")
        assert del_res.status_code == 200
        assert del_res.json() == {"catch_id": cid, "deleted_rows": 1, "deleted_photos": 1}
        assert load_catch_photo(photo4, db_path=live_db, **media_kwargs) is None

        # Missing catch -> 404
        assert client.patch("/api/catches/99999", json={"weight_grams": 10000}).status_code == 404
        assert client.delete("/api/catches/99999").status_code == 404


def test_catches_filtering_pagination_tackle_options_and_photo_key_env_isolation(
    tmp_path: Path,
) -> None:
    """Verify GET /api/catches filters/sorting/pagination, /api/tackle/options, photo_key env guards & OpenAPI."""
    clear_weather_cache()
    pin_hash = hash_passphrase("phase7-secret", iterations=1000)
    api, _, _, demo_dir, _ = _build_api(
        tmp_path,
        public_demo_enabled=True,
        pin_hash=pin_hash,
        weather_opener=_offline_weather_opener,
    )

    with TestClient(api) as client:
        # --- Public Demo Mode isolation & photo_key prefix guard ---
        boot = client.get("/api/bootstrap")
        assert boot.status_code == 200
        assert boot.json()["is_demo_mode"] is True
        demo_files = list(demo_dir.glob("demo_*.db"))
        assert len(demo_files) == 1
        demo_stem = demo_files[0].stem

        demo_sess = client.post(
            "/api/sessions",
            json={"lake_name": "Demo Pit", "starting_swim": "Demo Point", "start_time": "2026-06-15T08:00"},
        ).json()

        # Unsafe path traversal -> 400
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": demo_sess["id"],
                    "swim_name": "Demo Point",
                    "carp_type": "Mirror",
                    "rod": "Left",
                    "weight_grams": 10000,
                    "photo_key": "../secret.webp",
                },
            ).status_code
            == 400
        )
        # Live key or another Demo sandbox key in Demo Mode -> 403
        for forbidden_key in ("live/catches/dad.webp", "demo/demo_other/catches/x.webp"):
            assert (
                client.post(
                    "/api/catches",
                    json={
                        "session_id": demo_sess["id"],
                        "swim_name": "Demo Point",
                        "carp_type": "Mirror",
                        "rod": "Left",
                        "weight_grams": 10000,
                        "photo_key": forbidden_key,
                    },
                ).status_code
                == 403
            )
        # Own Demo sandbox prefix -> 201
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": demo_sess["id"],
                    "swim_name": "Demo Point",
                    "carp_type": "Mirror",
                    "rod": "Left",
                    "weight_grams": 10000,
                    "photo_key": f"demo/{demo_stem}/catches/ok.webp",
                },
            ).status_code
            == 201
        )

        # --- Unlock into Live Mode ---
        assert client.post("/api/auth/unlock", json={"passphrase": "phase7-secret"}).status_code == 200

        s_live = client.post(
            "/api/sessions",
            json={"lake_name": "Pit 2", "starting_swim": "The Point", "start_time": "2026-06-10T06:00"},
        ).json()
        # Live Mode rejects sandbox photo prefixes (403)
        for sandbox_key in ("demo/demo_abc/catches/x.webp", "test/catches/x.webp"):
            assert (
                client.post(
                    "/api/catches",
                    json={
                        "session_id": s_live["id"],
                        "swim_name": "The Point",
                        "carp_type": "Mirror",
                        "rod": "Left",
                        "weight_grams": 10000,
                        "photo_key": sandbox_key,
                    },
                ).status_code
                == 403
            )

        # Create 3 catches for filter/sort/pagination tests
        catches_seed = [
            {
                "session_id": s_live["id"],
                "swim_name": "The Point",
                "carp_type": "Mirror",
                "rod": "Left",
                "weight_grams": 10000,
                "caught_at": "2026-06-10T08:00",
                "bait": "Cell Boilie",
                "rig": "Spinner Rig",
                "photo_key": "live/catches/c1.webp",
            },
            {
                "session_id": s_live["id"],
                "swim_name": "The Point",
                "carp_type": "Common",
                "rod": "Middle",
                "weight_grams": 15000,
                "caught_at": "2026-06-10T12:00",
                "bait": "Krill Wafter",
                "rig": "Slip-D",
            },
            {
                "session_id": s_live["id"],
                "swim_name": "Willows",
                "carp_type": "Mirror",
                "rod": "Right",
                "weight_grams": 12500,
                "caught_at": "2026-06-11T05:00",
                "bait": "Cell Boilie",
                "rig": "Spinner Rig",
                "photo_key": "live/catches/c3.webp",
            },
        ]
        for payload in catches_seed:
            assert client.post("/api/catches", json=payload).status_code == 201

        # has_photo=true + sort_by=weight_desc
        photos_only = client.get("/api/catches", params={"has_photo": "true", "sort_by": "weight_desc"})
        assert photos_only.status_code == 200
        po = photos_only.json()
        assert po["total"] == 2
        assert [c["weight_grams"] for c in po["items"]] == [12500, 10000]

        # Default inclusive_weight=true includes exact 10000g; inclusive_weight=false excludes it
        inc = client.get("/api/catches", params={"min_grams": 10000})
        assert inc.status_code == 200
        assert inc.json()["total"] == 3

        exc = client.get("/api/catches", params={"min_grams": 10000, "inclusive_weight": "false"})
        assert exc.status_code == 200
        assert exc.json()["total"] == 2

        # Pagination + inverted range validation -> 400
        paged = client.get("/api/catches", params={"limit": 2, "offset": 0, "sort_by": "caught_at_asc"})
        assert paged.status_code == 200
        assert paged.json()["total"] == 3
        assert paged.json()["has_more"] is True
        assert [c["weight_grams"] for c in paged.json()["items"]] == [10000, 15000]

        assert client.get("/api/catches", params={"min_grams": 15000, "max_grams": 10000}).status_code == 400
        assert (
            client.get(
                "/api/catches",
                params={"date_from": "2026-06-12", "date_to": "2026-06-10"},
            ).status_code
            == 400
        )

        # GET /api/tackle/options returns lakes, swims_by_lake, all_swims, baits, rigs
        tackle = client.get("/api/tackle/options")
        assert tackle.status_code == 200
        assert tackle.json() == {
            "lakes": ["Pit 2"],
            "swims_by_lake": {"Pit 2": ["The Point", "Willows"]},
            "all_swims": ["The Point", "Willows"],
            "baits": ["Cell Boilie", "Krill Wafter"],
            "rigs": ["Slip-D", "Spinner Rig"],
        }

        # --- Switch to Test Mode -> isolated DB & live/ photo_key blocked (403) ---
        client.cookies.set(ENV_MODE_COOKIE_NAME, "test")
        assert client.get("/api/sessions").json()["total"] == 0
        s_test = client.post(
            "/api/sessions",
            json={"lake_name": "Test Pool", "starting_swim": "Test Peg", "start_time": "2026-06-15T08:00"},
        ).json()
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": s_test["id"],
                    "swim_name": "Test Peg",
                    "carp_type": "Common",
                    "rod": "Left",
                    "weight_grams": 9000,
                    "photo_key": "live/catches/nope.webp",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/catches",
                json={
                    "session_id": s_test["id"],
                    "swim_name": "Test Peg",
                    "carp_type": "Common",
                    "rod": "Left",
                    "weight_grams": 9000,
                    "photo_key": "test/catches/ok.webp",
                },
            ).status_code
            == 201
        )

    # Verify full Phase 7 OpenAPI contract on module-level app
    schema = default_app.openapi()
    paths = set(schema["paths"].keys())
    expected_paths = {
        "/api/sessions",
        "/api/sessions/active",
        "/api/sessions/{session_id}",
        "/api/sessions/{session_id}/end",
        "/api/sessions/{session_id}/stints/switch",
        "/api/stints/{stint_id}",
        "/api/catches",
        "/api/catches/{catch_id}",
        "/api/tackle/options",
    }
    assert expected_paths.issubset(paths)
