"""FastAPI router for Live Bankside Conditions, Spawning Radar & Lake Locations."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.dependencies import (
    RequestContext,
    get_request_context,
    should_record_demo_telemetry,
)
from src.api.schemas.photos_conditions import (
    ConditionsLakeOptionDTO,
    ConditionsLakesResponseDTO,
    ConditionsReportDTO,
    ConditionsResponseDTO,
    LakeLocationDeleteResponseDTO,
    LakeLocationDTO,
    LakeLocationManualRequest,
    LakeLocationPostcodeRequest,
)
from src.database.db import (
    delete_lake_location,
    get_all_lake_locations,
    get_known_lakes,
    get_lake_location,
)
from src.services.lake_service import (
    format_slider_day_label,
    load_lake_conditions_report,
    save_lake_location_from_postcode,
    save_lake_location_manual,
)
from src.utils.conditions import SLIDER_MAX_DAYS, SLIDER_MIN_DAYS

router = APIRouter(prefix="/api", tags=["conditions", "lakes"])


def _clean_lake_param(lake: str) -> str:
    cleaned = lake.strip()
    if not cleaned:
        raise ValueError("Lake name cannot be empty.")
    return cleaned


def _resolve_stored_lake_name(lake_name: str, db_path: Path) -> str:
    """Resolve a lake name to its canonical stored key in lake_locations (case-insensitive fallback)."""
    clean = _clean_lake_param(lake_name)
    if get_lake_location(clean, db_path=db_path) is not None:
        return clean
    target_cf = clean.casefold()
    for row in get_all_lake_locations(db_path=db_path):
        stored = str(row["lake"]).strip()
        if stored.casefold() == target_cf:
            return stored
    return clean


@router.get("/conditions/lakes", response_model=ConditionsLakesResponseDTO)
def list_conditions_lakes(
    ctx: RequestContext = Depends(get_request_context),
) -> ConditionsLakesResponseDTO:
    """Return merged known lakes with saved ~1.1 km privacy-rounded coordinates (or null)."""
    merged: dict[str, ConditionsLakeOptionDTO] = {}

    for loc in get_all_lake_locations(db_path=ctx.active_db_path):
        name = str(loc["lake"]).strip()
        if name and name.casefold() not in merged:
            merged[name.casefold()] = ConditionsLakeOptionDTO(
                lake=name,
                configured=True,
                latitude=float(loc["latitude"]),
                longitude=float(loc["longitude"]),
            )

    for lake in get_known_lakes(db_path=ctx.active_db_path):
        name = str(lake).strip()
        if name and name.casefold() not in merged:
            merged[name.casefold()] = ConditionsLakeOptionDTO(
                lake=name,
                configured=False,
                latitude=None,
                longitude=None,
            )

    ordered = sorted(merged.values(), key=lambda item: item.lake.casefold())
    return ConditionsLakesResponseDTO(lakes=ordered)


@router.get("/conditions", response_model=ConditionsResponseDTO)
def get_lake_conditions(
    lake: str = Query(..., min_length=1),
    day_offset: int = Query(default=0, ge=SLIDER_MIN_DAYS, le=SLIDER_MAX_DAYS),
    ctx: RequestContext = Depends(get_request_context),
) -> ConditionsResponseDTO:
    """Return bankside weather, offline lunar data, and UK carp spawning estimate for -7..+7 days."""
    clean_lake = _clean_lake_param(lake)
    target_lake = _resolve_stored_lake_name(clean_lake, ctx.active_db_path)
    day_label = format_slider_day_label(day_offset, now=ctx.now)

    loc, report = load_lake_conditions_report(
        target_lake,
        day_offset=day_offset,
        db_path=ctx.active_db_path,
        now=ctx.now,
        opener=ctx.weather_opener,
    )
    if loc is None or report is None:
        return ConditionsResponseDTO(
            lake=clean_lake,
            day_offset=day_offset,
            day_label=day_label,
            configured=False,
            location=None,
            report=None,
        )

    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "conditions_viewed",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            now=ctx.now,
        )

    return ConditionsResponseDTO(
        lake=str(loc["lake"]),
        day_offset=day_offset,
        day_label=day_label,
        configured=True,
        location=LakeLocationDTO.from_row(loc),
        report=ConditionsReportDTO.from_report(report),
    )


@router.put("/lakes/locations/postcode", response_model=LakeLocationDTO)
def upsert_lake_location_postcode(
    payload: LakeLocationPostcodeRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> LakeLocationDTO:
    """Resolve a UK outward/full postcode to ~1.1 km rounded coordinates and persist it."""
    try:
        saved = save_lake_location_from_postcode(
            payload.lake,
            payload.postcode,
            db_path=ctx.active_db_path,
            opener=ctx.weather_opener,
        )
    except RuntimeError as err:
        raise HTTPException(status_code=503, detail=str(err)) from err
    return LakeLocationDTO.from_row(saved)


@router.put("/lakes/locations/manual", response_model=LakeLocationDTO)
def upsert_lake_location_manual(
    payload: LakeLocationManualRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> LakeLocationDTO:
    """Save approximate manual coordinates (automatically rounded to ~1.1 km swim privacy)."""
    saved = save_lake_location_manual(
        payload.lake,
        payload.latitude,
        payload.longitude,
        db_path=ctx.active_db_path,
    )
    return LakeLocationDTO.from_row(saved)


@router.delete("/lakes/locations/{lake}", response_model=LakeLocationDeleteResponseDTO)
def remove_lake_location(
    lake: str,
    ctx: RequestContext = Depends(get_request_context),
) -> LakeLocationDeleteResponseDTO:
    """Delete saved coordinates for a lake."""
    clean_lake = _clean_lake_param(lake)
    target_lake = _resolve_stored_lake_name(clean_lake, ctx.active_db_path)
    deleted_rows = delete_lake_location(target_lake, db_path=ctx.active_db_path)
    return LakeLocationDeleteResponseDTO(lake=target_lake, deleted_rows=deleted_rows)
