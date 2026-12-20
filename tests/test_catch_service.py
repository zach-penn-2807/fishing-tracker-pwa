"""Headless unit and architectural boundary tests for Frontend Migration Phase 4."""

from __future__ import annotations

import ast
import json
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from src.database.db import (
    get_active_session,
    get_catch_by_id,
    get_session_stints,
    init_db,
    start_session,
    switch_swim,
    upsert_lake_location,
)
from src.services import catch_service
from src.services.catch_service import (
    CatchMutationResult,
    DeleteCatchResult,
    DeleteSessionResult,
    DeleteStintResult,
    create_catch_record,
    delete_catch_with_media,
    delete_session_with_media,
    delete_stint_with_media,
    edit_catch_record,
)
from src.ui import formatting as ui_formatting
from src.utils import formatting as utils_formatting
from src.utils.media import load_catch_photo, upload_catch_photo
from src.utils.weather import clear_weather_cache

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_jpeg(color: tuple[int, int, int] = (20, 120, 80)) -> bytes:
    img = Image.new("RGB", (320, 240), color=color)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _iter_imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    return imported


def _make_online_opener(
    *,
    pressure_prev: float = 1011.0,
    pressure_now: float = 1015.0,
    temp_c: float = 18.5,
) -> Any:
    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        return _FakeResponse(
            {
                "hourly": {
                    "time": ["2026-06-15T06:00", "2026-06-15T12:00"],
                    "pressure_msl": [pressure_prev, pressure_now],
                    "wind_speed_10m": [7.0, 10.5],
                    "wind_direction_10m": [225.0, 225.0],
                    "temperature_2m": [14.0, temp_c],
                }
            }
        )

    return fake_opener


def _offline_opener(req: Any, timeout: float = 0.0) -> Any:
    raise TimeoutError("simulated offline")


def test_layer_boundaries_and_formatting_shim_parity() -> None:
    """Assert zero src.ui/streamlit imports in src/utils and src/services, and zero sessions_tab -> log_tab imports."""
    for folder in (REPO_ROOT / "src" / "utils", REPO_ROOT / "src" / "services"):
        for py_file in sorted(folder.glob("*.py")):
            modules = _iter_imported_modules(py_file)
            forbidden = [
                mod
                for mod in modules
                if mod == "streamlit"
                or mod.startswith("streamlit.")
                or mod == "src.ui"
                or mod.startswith("src.ui.")
            ]
            assert forbidden == [], f"{py_file.name} has forbidden UI/Streamlit imports: {forbidden}"

    sessions_imports = _iter_imported_modules(REPO_ROOT / "src" / "ui" / "sessions_tab.py")
    assert not any(
        mod == "src.ui.log_tab" or mod.startswith("src.ui.log_tab.") for mod in sessions_imports
    )

    for symbol in ui_formatting.__all__:
        assert getattr(ui_formatting, symbol) is getattr(utils_formatting, symbol)


def test_create_catch_record_weather_photo_and_non_blocking_fallbacks(tmp_path: Path) -> None:
    clear_weather_cache()
    db_path = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"
    init_db(db_path, force=True)

    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T06:00", db_path=db_path)
    media_kwargs = {"live_db_path": live_db, "local_media_dir": local_media}

    # 1. Configured lake + valid photo_bytes -> weather, moon, photo all populated, zero notices
    created = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=13608,
        caught_at="2026-06-15T12:00",
        description="Dark scaly",
        notes="Over hemp",
        bait="Cell Boilie",
        rig="Ronnie Rig",
        photo_bytes=_make_jpeg(),
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 30, tzinfo=UTC),
        opener=_make_online_opener(),
        media_kwargs=media_kwargs,
    )
    assert isinstance(created, CatchMutationResult)
    assert created.notices == ()
    assert created.stint_mismatch is None
    assert created.catch["air_pressure_hpa"] == 1015.0
    assert created.catch["pressure_trend"] == "Rising"
    assert created.catch["moonrise_at"] is not None
    assert created.catch["bait"] == "Cell Boilie"
    assert created.catch["rig"] == "Ronnie Rig"
    assert created.catch["photo_key"] is not None
    assert (
        load_catch_photo(created.catch["photo_key"], db_path=db_path, **media_kwargs) is not None
    )

    # 2. Unconfigured lake + corrupt photo -> non-blocking save with notices
    sid2 = start_session("Unconfigured Lake", "Bay", start_time="2026-06-16T06:00", db_path=db_path)
    fallback = create_catch_record(
        session_id=sid2,
        lake_name="Unconfigured Lake",
        swim_name="Bay",
        carp_type="Common",
        rod="Middle",
        weight_grams=9072,
        caught_at="2026-06-16T10:00",
        photo_bytes=b"corrupt-bytes",
        db_path=db_path,
        now=datetime(2026, 6, 16, 10, 30, tzinfo=UTC),
        opener=_make_online_opener(),
        media_kwargs=media_kwargs,
    )
    assert fallback.catch["photo_key"] is None
    assert fallback.catch["air_pressure_hpa"] is None
    assert len(fallback.notices) == 2
    assert any("No coordinates saved" in n for n in fallback.notices)
    assert any("Catch saved without photo" in n for n in fallback.notices)

    # 3. Pre-uploaded photo_key (FastAPI path) + mutual-exclusion guard
    pre_key = upload_catch_photo(_make_jpeg((120, 40, 20)), db_path=db_path, **media_kwargs)
    api_created = create_catch_record(
        session_id=sid2,
        lake_name="Unconfigured Lake",
        swim_name="Bay",
        carp_type="Mirror",
        rod="Right",
        weight_grams=11340,
        caught_at="2026-06-16T11:00",
        photo_key=pre_key,
        db_path=db_path,
        media_kwargs=media_kwargs,
    )
    assert api_created.catch["photo_key"] == pre_key

    with pytest.raises(ValueError, match="not both"):
        create_catch_record(
            session_id=sid2,
            lake_name="Unconfigured Lake",
            swim_name="Bay",
            carp_type="Mirror",
            rod="Left",
            weight_grams=10000,
            caught_at="2026-06-16T12:00",
            photo_bytes=_make_jpeg(),
            photo_key=pre_key,
            db_path=db_path,
            media_kwargs=media_kwargs,
        )

    with pytest.raises(ValueError, match="greater than zero"):
        create_catch_record(
            session_id=sid2,
            lake_name="Unconfigured Lake",
            swim_name="Bay",
            carp_type="Mirror",
            rod="Left",
            weight_grams=0,
            caught_at="2026-06-16T12:00",
            db_path=db_path,
        )


def test_create_catch_record_rolls_back_fresh_upload_on_db_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_weather_cache()
    db_path = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"
    init_db(db_path, force=True)

    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T06:00", db_path=db_path)
    media_kwargs = {"live_db_path": live_db, "local_media_dir": local_media}

    def _fail_log_catch(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("simulated DB failure")

    monkeypatch.setattr(catch_service, "log_catch", _fail_log_catch)

    with pytest.raises(RuntimeError, match="simulated DB failure"):
        create_catch_record(
            session_id=sid,
            lake_name="Pit 2",
            swim_name="The Point",
            carp_type="Mirror",
            rod="Left",
            weight_grams=12000,
            caught_at="2026-06-15T10:00",
            photo_bytes=_make_jpeg(),
            db_path=db_path,
            media_kwargs=media_kwargs,
        )

    # Freshly uploaded WebP must have been cleaned up automatically
    remaining_files = list(local_media.rglob("*.webp")) if local_media.exists() else []
    assert remaining_files == []


def test_create_catch_record_stint_mismatch_immediate_save_and_confirm_stint_id(
    tmp_path: Path,
) -> None:
    clear_weather_cache()
    db_path = tmp_path / "stint_mismatch.db"
    init_db(db_path, force=True)

    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T08:00", db_path=db_path)
    stint1 = get_session_stints(sid, db_path=db_path)[0]
    stint2_id = switch_swim(sid, "Willows", switched_at="2026-06-15T12:00", db_path=db_path)

    # 1. Backdated catch logged under Willows (stint2) at 10:00 -> saves immediately & returns mismatch
    backdated = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="Willows",
        carp_type="Mirror",
        rod="Left",
        weight_grams=12500,
        caught_at="2026-06-15T10:00",
        swim_stint_id=stint2_id,
        bait="Krill Wafter",
        db_path=db_path,
    )
    assert get_catch_by_id(backdated.catch["id"], db_path=db_path) is not None
    assert backdated.stint_mismatch is not None
    assert backdated.stint_mismatch["id"] == stint1["id"]
    assert backdated.stint_mismatch["swim_name"] == "The Point"

    # Reassigning via partial edit preserves tackle and resolves mismatch
    reassigned = edit_catch_record(
        backdated.catch["id"],
        swim_name=stint1["swim_name"],
        swim_stint_id=int(stint1["id"]),
        db_path=db_path,
    )
    assert reassigned.stint_mismatch is None
    assert reassigned.catch["swim_name"] == "The Point"
    assert reassigned.catch["swim_stint_id"] == stint1["id"]
    assert reassigned.catch["bait"] == "Krill Wafter"

    # 2. Upfront confirm_stint_id assigns directly with zero mismatch
    confirmed = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="Willows",
        carp_type="Common",
        rod="Right",
        weight_grams=9800,
        caught_at="2026-06-15T10:30",
        confirm_stint_id=int(stint1["id"]),
        db_path=db_path,
    )
    assert confirmed.stint_mismatch is None
    assert confirmed.catch["swim_stint_id"] == stint1["id"]
    assert confirmed.catch["swim_name"] == "The Point"

    # 3. confirm_stint_id from a different session is rejected
    other_sid = start_session("North Lake", "Bay", start_time="2026-06-16T08:00", db_path=db_path)
    with pytest.raises(ValueError, match="does not belong"):
        create_catch_record(
            session_id=other_sid,
            lake_name="North Lake",
            swim_name="Bay",
            carp_type="Mirror",
            rod="Middle",
            weight_grams=10000,
            caught_at="2026-06-16T09:00",
            confirm_stint_id=int(stint1["id"]),
            db_path=db_path,
        )

    # 4. Omitting swim_stint_id auto-links when swim_name matches the timestamp's stint
    auto_linked = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Middle",
        weight_grams=11000,
        caught_at="2026-06-15T09:15",
        db_path=db_path,
    )
    assert auto_linked.stint_mismatch is None
    assert auto_linked.catch["swim_stint_id"] == stint1["id"]


def test_edit_catch_record_partial_sentinel_weather_photo_and_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_weather_cache()
    db_path = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"
    init_db(db_path, force=True)

    upsert_lake_location("Pit 2", 52.04, -0.76, db_path=db_path)
    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T06:00", db_path=db_path)
    media_kwargs = {"live_db_path": live_db, "local_media_dir": local_media}

    created = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=12000,
        caught_at="2026-06-15T12:00",
        description="Split tail",
        notes="Margin",
        bait="Cell Boilie",
        rig="Spinner Rig",
        photo_bytes=_make_jpeg((10, 80, 40)),
        db_path=db_path,
        now=datetime(2026, 6, 15, 12, 30, tzinfo=UTC),
        opener=_make_online_opener(),
        media_kwargs=media_kwargs,
    )
    cid = int(created.catch["id"])
    orig_photo = created.catch["photo_key"]
    assert orig_photo is not None

    cache_clears = 0

    def _on_deleted() -> None:
        nonlocal cache_clears
        cache_clears += 1

    # 1. Partial PATCH: update only weight_grams -> preserves tackle, notes, weather, photo
    patched = edit_catch_record(
        cid,
        weight_grams=12500,
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        media_kwargs=media_kwargs,
    )
    assert patched.catch["weight_grams"] == 12500
    assert patched.catch["bait"] == "Cell Boilie"
    assert patched.catch["rig"] == "Spinner Rig"
    assert patched.catch["description"] == "Split tail"
    assert patched.catch["notes"] == "Margin"
    assert patched.catch["air_pressure_hpa"] == 1015.0
    assert patched.catch["photo_key"] == orig_photo
    assert patched.deleted_photos == 0
    assert cache_clears == 0

    # 2. Timestamp change offline -> clears stale weather, keeps tackle & photo
    clear_weather_cache()
    time_edited = edit_catch_record(
        cid,
        caught_at="2026-06-16T14:00",
        db_path=db_path,
        now=datetime(2026, 6, 16, 15, 0, tzinfo=UTC),
        opener=_offline_opener,
        on_photos_deleted=_on_deleted,
        media_kwargs=media_kwargs,
    )
    assert time_edited.catch["air_pressure_hpa"] is None
    assert time_edited.catch["bait"] == "Cell Boilie"
    assert time_edited.catch["photo_key"] == orig_photo
    assert any("cleared stale weather" in n.lower() for n in time_edited.notices)

    # 3. Failed photo replace -> preserves existing photo & warns
    bad_replace = edit_catch_record(
        cid,
        photo_bytes=b"not-an-image",
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        media_kwargs=media_kwargs,
    )
    assert bad_replace.catch["photo_key"] == orig_photo
    assert bad_replace.deleted_photos == 0
    assert any("Photo not updated" in n for n in bad_replace.notices)
    assert cache_clears == 0

    # 4. Successful photo_bytes replace -> deletes old photo post-commit & invokes callback
    replaced = edit_catch_record(
        cid,
        photo_bytes=_make_jpeg((150, 50, 20)),
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        media_kwargs=media_kwargs,
    )
    new_photo = replaced.catch["photo_key"]
    assert new_photo is not None and new_photo != orig_photo
    assert replaced.deleted_photos == 1
    assert cache_clears == 1
    assert load_catch_photo(orig_photo, db_path=db_path, **media_kwargs) is None
    assert load_catch_photo(new_photo, db_path=db_path, **media_kwargs) is not None

    # 5. FastAPI photo_key replace & explicit photo_key=None removal
    api_key = upload_catch_photo(_make_jpeg((30, 30, 180)), db_path=db_path, **media_kwargs)
    api_replaced = edit_catch_record(
        cid,
        photo_key=api_key,
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        media_kwargs=media_kwargs,
    )
    assert api_replaced.catch["photo_key"] == api_key
    assert api_replaced.deleted_photos == 1
    assert cache_clears == 2
    assert load_catch_photo(new_photo, db_path=db_path, **media_kwargs) is None

    removed = edit_catch_record(
        cid,
        photo_key=None,
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        media_kwargs=media_kwargs,
    )
    assert removed.catch["photo_key"] is None
    assert removed.deleted_photos == 1
    assert cache_clears == 3
    assert load_catch_photo(api_key, db_path=db_path, **media_kwargs) is None

    # 6. Validation errors & LookupError
    with pytest.raises(ValueError, match="not both"):
        edit_catch_record(cid, photo_bytes=_make_jpeg(), photo_key="test/catches/x.webp", db_path=db_path)
    with pytest.raises(ValueError, match="remove_photo"):
        edit_catch_record(cid, photo_key="test/catches/x.webp", remove_photo=True, db_path=db_path)
    with pytest.raises(LookupError):
        edit_catch_record(999999, weight_grams=10000, db_path=db_path)

    # 7. Fresh-upload rollback on DB failure preserves existing photo and deletes only new upload
    reattached = edit_catch_record(
        cid,
        photo_bytes=_make_jpeg((20, 140, 140)),
        db_path=db_path,
        media_kwargs=media_kwargs,
    )
    kept_key = reattached.catch["photo_key"]
    assert kept_key is not None

    def _fail_update(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise RuntimeError("simulated update failure")

    monkeypatch.setattr(catch_service, "update_catch", _fail_update)

    with pytest.raises(RuntimeError, match="simulated update failure"):
        edit_catch_record(
            cid,
            photo_bytes=_make_jpeg((200, 10, 10)),
            db_path=db_path,
            media_kwargs=media_kwargs,
        )

    remaining = list(local_media.rglob("*.webp"))
    assert len(remaining) == 1
    assert load_catch_photo(kept_key, db_path=db_path, **media_kwargs) is not None


def test_delete_catch_stint_and_session_with_media_cascade_and_callbacks(tmp_path: Path) -> None:
    clear_weather_cache()
    db_path = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing.db"
    local_media = tmp_path / "media_local"
    init_db(db_path, force=True)
    media_kwargs = {"live_db_path": live_db, "local_media_dir": local_media}

    sid = start_session("Pit 2", "The Point", start_time="2026-06-15T08:00", db_path=db_path)
    stint1 = get_session_stints(sid, db_path=db_path)[0]
    stint2_id = switch_swim(sid, "Willows", switched_at="2026-06-15T12:00", db_path=db_path)

    c_point = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="The Point",
        carp_type="Mirror",
        rod="Left",
        weight_grams=11000,
        caught_at="2026-06-15T09:00",
        swim_stint_id=int(stint1["id"]),
        photo_bytes=_make_jpeg((10, 20, 30)),
        db_path=db_path,
        media_kwargs=media_kwargs,
    )
    c_willow_1 = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="Willows",
        carp_type="Common",
        rod="Middle",
        weight_grams=10000,
        caught_at="2026-06-15T13:00",
        swim_stint_id=stint2_id,
        photo_bytes=_make_jpeg((40, 50, 60)),
        db_path=db_path,
        media_kwargs=media_kwargs,
    )
    c_willow_2 = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="Willows",
        carp_type="Mirror",
        rod="Right",
        weight_grams=14000,
        caught_at="2026-06-15T14:00",
        swim_stint_id=stint2_id,
        photo_bytes=_make_jpeg((70, 80, 90)),
        db_path=db_path,
        media_kwargs=media_kwargs,
    )
    c_no_photo = create_catch_record(
        session_id=sid,
        lake_name="Pit 2",
        swim_name="Willows",
        carp_type="Common",
        rod="Left",
        weight_grams=8500,
        caught_at="2026-06-15T14:30",
        swim_stint_id=stint2_id,
        db_path=db_path,
        media_kwargs=media_kwargs,
    )

    cache_clears = 0

    def _on_deleted() -> None:
        nonlocal cache_clears
        cache_clears += 1

    # 1. Delete catch without photo -> does NOT fire cache callback
    del_no_photo = delete_catch_with_media(
        int(c_no_photo.catch["id"]),
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        **media_kwargs,
    )
    assert isinstance(del_no_photo, DeleteCatchResult)
    assert del_no_photo.deleted_rows == 1
    assert del_no_photo.deleted_photos == 0
    assert cache_clears == 0

    # 2. Delete catch with photo -> deletes photo & fires callback
    del_with_photo = delete_catch_with_media(
        int(c_willow_1.catch["id"]),
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        **media_kwargs,
    )
    assert del_with_photo.deleted_rows == 1
    assert del_with_photo.deleted_photos == 1
    assert cache_clears == 1
    assert load_catch_photo(c_willow_1.catch["photo_key"], db_path=db_path, **media_kwargs) is None

    # 3. Delete active stint -> reopens previous stint (The Point) & cascades remaining photo
    del_stint = delete_stint_with_media(
        stint2_id,
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        **media_kwargs,
    )
    assert isinstance(del_stint, DeleteStintResult)
    assert del_stint.was_active is True
    assert del_stint.catches_deleted == 1
    assert del_stint.deleted_photos == 1
    assert del_stint.restored_stint is not None
    assert del_stint.restored_stint["id"] == stint1["id"]
    assert cache_clears == 2
    assert load_catch_photo(c_willow_2.catch["photo_key"], db_path=db_path, **media_kwargs) is None
    active = get_active_session(db_path=db_path)
    assert active is not None and active["active_stint"]["swim_name"] == "The Point"

    # 4. Delete session -> cascades remaining stint + catch + photo
    del_session = delete_session_with_media(
        sid,
        db_path=db_path,
        on_photos_deleted=_on_deleted,
        **media_kwargs,
    )
    assert isinstance(del_session, DeleteSessionResult)
    assert del_session.sessions_deleted == 1
    assert del_session.swim_stints_deleted == 1
    assert del_session.catches_deleted == 1
    assert del_session.deleted_photos == 1
    assert cache_clears == 3
    assert load_catch_photo(c_point.catch["photo_key"], db_path=db_path, **media_kwargs) is None
    assert list(local_media.rglob("*.webp")) == []

    # 5. Missing IDs raise LookupError
    with pytest.raises(LookupError):
        delete_catch_with_media(999999, db_path=db_path, **media_kwargs)
    with pytest.raises(LookupError):
        delete_stint_with_media(999999, db_path=db_path, **media_kwargs)
    with pytest.raises(LookupError):
        delete_session_with_media(999999, db_path=db_path, **media_kwargs)
