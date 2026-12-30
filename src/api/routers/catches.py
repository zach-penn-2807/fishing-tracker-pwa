"""FastAPI router for Catches CRUD and Tackle Options (``/api/catches/*``, ``/api/tackle/options``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status

from src.api.dependencies import (
    RequestContext,
    get_request_context,
    should_record_demo_telemetry,
    validate_photo_key_for_context,
)
from src.api.schemas.fishing import (
    CarpType,
    CatchCreateRequest,
    CatchDeleteResponse,
    CatchDTO,
    CatchMutationResponse,
    CatchUpdateRequest,
    PaginatedCatchesDTO,
    RodPosition,
    SwimStintDTO,
    TackleOptionsDTO,
)
from src.database.db import (
    CatchSortBy,
    count_catches,
    get_catch_by_id,
    get_session_by_id,
    get_stint_by_id,
    get_tackle_options,
    query_catches,
)
from src.services.catch_service import (
    create_catch_record,
    delete_catch_with_media,
    edit_catch_record,
    format_iso_minute,
)

router = APIRouter(prefix="/api", tags=["catches", "tackle"])


def _default_now_iso(ctx: RequestContext) -> str:
    current = ctx.now if ctx.now is not None else datetime.now()
    if current.tzinfo is not None:
        current = current.replace(tzinfo=None)
    return format_iso_minute(current)


@router.get("/catches", response_model=PaginatedCatchesDTO)
def list_catches(
    session_id: int | None = Query(default=None, gt=0),
    lake_name: list[str] | None = Query(default=None),
    swim_name: list[str] | None = Query(default=None),
    carp_type: list[CarpType] | None = Query(default=None),
    rod: list[RodPosition] | None = Query(default=None),
    moon_phase: list[str] | None = Query(default=None),
    min_grams: int | None = Query(default=None, ge=0),
    max_grams: int | None = Query(default=None, ge=0),
    bait: list[str] | None = Query(default=None),
    rig: list[str] | None = Query(default=None),
    pressure_trend: list[str] | None = Query(default=None),
    wind_direction: list[str] | None = Query(default=None),
    season: list[str] | None = Query(default=None),
    date_from: str | None = None,
    date_to: str | None = None,
    inclusive_weight: bool = True,
    has_photo: bool | None = None,
    sort_by: CatchSortBy = "caught_at_desc",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> PaginatedCatchesDTO:
    """List catches with multi-value compound filtering, season filtering, sorting, and pagination."""
    if min_grams is not None and max_grams is not None and min_grams > max_grams:
        raise ValueError("min_grams cannot be greater than max_grams.")

    clean_from = date_from.strip() if date_from else None
    clean_to = date_to.strip() if date_to else None
    if clean_from and clean_to and clean_from > clean_to:
        raise ValueError("date_from cannot be later than date_to.")

    rows = query_catches(
        session_id=session_id,
        min_grams=min_grams,
        max_grams=max_grams,
        db_path=ctx.active_db_path,
        lake_names=lake_name,
        swim_names=swim_name,
        carp_types=carp_type,
        rods=rod,
        moon_phases=moon_phase,
        baits=bait,
        rigs=rig,
        pressure_trends=pressure_trend,
        wind_directions=wind_direction,
        seasons=season,
        date_from=clean_from,
        date_to=clean_to,
        inclusive_weight=inclusive_weight,
        has_photo=has_photo,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    total = count_catches(
        session_id=session_id,
        min_grams=min_grams,
        max_grams=max_grams,
        db_path=ctx.active_db_path,
        lake_names=lake_name,
        swim_names=swim_name,
        carp_types=carp_type,
        rods=rod,
        moon_phases=moon_phase,
        baits=bait,
        rigs=rig,
        pressure_trends=pressure_trend,
        wind_directions=wind_direction,
        seasons=season,
        date_from=clean_from,
        date_to=clean_to,
        inclusive_weight=inclusive_weight,
        has_photo=has_photo,
    )
    items = [CatchDTO.from_row(row) for row in rows]
    return PaginatedCatchesDTO(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.post(
    "/catches",
    response_model=CatchMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_catch_endpoint(
    payload: CatchCreateRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> CatchMutationResponse:
    """Log a catch with weather/moon enrichment, env-safe photo_key, and stint-mismatch check."""
    session_row = get_session_by_id(payload.session_id, db_path=ctx.active_db_path)
    if session_row is None:
        raise LookupError(f"Session {payload.session_id} not found.")

    session_lake = str(session_row["lake_name"]).strip()
    if payload.lake_name is not None and payload.lake_name.strip():
        if payload.lake_name.strip().casefold() != session_lake.casefold():
            raise ValueError(
                f"lake_name {payload.lake_name!r} does not match session "
                f"{payload.session_id}'s lake {session_lake!r}."
            )

    if payload.swim_stint_id is not None:
        stint = get_stint_by_id(payload.swim_stint_id, db_path=ctx.active_db_path)
        if stint is None or int(stint["session_id"]) != payload.session_id:
            raise ValueError(
                f"Swim stint {payload.swim_stint_id} does not belong to session {payload.session_id}."
            )

    validated_photo_key = validate_photo_key_for_context(payload.photo_key, ctx)
    caught_ts = payload.caught_at or _default_now_iso(ctx)

    result = create_catch_record(
        session_id=payload.session_id,
        lake_name=session_lake,
        swim_name=payload.swim_name or "",
        carp_type=payload.carp_type,
        rod=payload.rod,
        weight_grams=payload.weight_grams,
        caught_at=caught_ts,
        swim_stint_id=payload.swim_stint_id,
        confirm_stint_id=payload.confirm_stint_id,
        description=payload.description,
        notes=payload.notes,
        bait=payload.bait,
        rig=payload.rig,
        photo_key=validated_photo_key,
        db_path=ctx.active_db_path,
        now=ctx.now,
        opener=ctx.weather_opener,
        media_kwargs=ctx.media_kwargs(),
    )
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "catch_logged",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            now=ctx.now,
        )
    return CatchMutationResponse(
        catch=CatchDTO.from_row(result.catch),
        stint_mismatch=(
            SwimStintDTO.from_row(result.stint_mismatch)
            if result.stint_mismatch is not None
            else None
        ),
        notices=list(result.notices),
        deleted_photos=result.deleted_photos,
    )


@router.patch("/catches/{catch_id}", response_model=CatchMutationResponse)
def patch_catch_endpoint(
    catch_id: int,
    payload: CatchUpdateRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> CatchMutationResponse:
    """Partially update a catch preserving omitted automated fields via sentinel defaults."""
    existing = get_catch_by_id(catch_id, db_path=ctx.active_db_path)
    if existing is None:
        raise LookupError(f"Catch {catch_id} not found.")

    fields = payload.model_fields_set
    edit_kwargs: dict[str, Any] = {}

    if "carp_type" in fields:
        if payload.carp_type is None:
            raise ValueError("carp_type cannot be null.")
        edit_kwargs["carp_type"] = payload.carp_type

    if "rod" in fields:
        if payload.rod is None:
            raise ValueError("rod cannot be null.")
        edit_kwargs["rod"] = payload.rod

    if "weight_grams" in fields:
        if payload.weight_grams is None:
            raise ValueError("weight_grams cannot be null.")
        edit_kwargs["weight_grams"] = payload.weight_grams

    if "caught_at" in fields:
        if payload.caught_at is None:
            raise ValueError("caught_at cannot be null.")
        edit_kwargs["caught_at"] = payload.caught_at

    if "description" in fields:
        edit_kwargs["description"] = payload.description if payload.description is not None else ""

    if "notes" in fields:
        edit_kwargs["notes"] = payload.notes if payload.notes is not None else ""

    if "swim_stint_id" in fields:
        if payload.swim_stint_id is not None:
            target_stint = get_stint_by_id(payload.swim_stint_id, db_path=ctx.active_db_path)
            if target_stint is None or int(target_stint["session_id"]) != int(
                existing["session_id"]
            ):
                raise ValueError(
                    f"Swim stint {payload.swim_stint_id} does not belong to session "
                    f"{existing['session_id']}."
                )
            edit_kwargs["swim_stint_id"] = int(target_stint["id"])
            if "swim_name" not in fields:
                edit_kwargs["swim_name"] = str(target_stint["swim_name"])
        else:
            edit_kwargs["swim_stint_id"] = None

    if "swim_name" in fields:
        if payload.swim_name is None or not payload.swim_name.strip():
            raise ValueError("Swim name cannot be empty.")
        edit_kwargs["swim_name"] = payload.swim_name.strip()

    if "bait" in fields:
        edit_kwargs["bait"] = payload.bait

    if "rig" in fields:
        edit_kwargs["rig"] = payload.rig

    if payload.remove_photo:
        if "photo_key" in fields and payload.photo_key is not None:
            raise ValueError("Cannot set photo_key and remove_photo=True at the same time.")
        edit_kwargs["remove_photo"] = True
    elif "photo_key" in fields:
        edit_kwargs["photo_key"] = validate_photo_key_for_context(payload.photo_key, ctx)

    result = edit_catch_record(
        catch_id,
        db_path=ctx.active_db_path,
        now=ctx.now,
        opener=ctx.weather_opener,
        media_kwargs=ctx.media_kwargs(),
        **edit_kwargs,
    )
    return CatchMutationResponse(
        catch=CatchDTO.from_row(result.catch),
        stint_mismatch=(
            SwimStintDTO.from_row(result.stint_mismatch)
            if result.stint_mismatch is not None
            else None
        ),
        notices=list(result.notices),
        deleted_photos=result.deleted_photos,
    )


@router.delete("/catches/{catch_id}", response_model=CatchDeleteResponse)
def delete_catch_endpoint(
    catch_id: int,
    ctx: RequestContext = Depends(get_request_context),
) -> CatchDeleteResponse:
    """Delete a catch record and clean up its attached photo post-commit."""
    result = delete_catch_with_media(
        catch_id,
        db_path=ctx.active_db_path,
        **ctx.media_kwargs(),
    )
    return CatchDeleteResponse(
        catch_id=result.catch_id,
        deleted_rows=result.deleted_rows,
        deleted_photos=result.deleted_photos,
    )


@router.get("/tackle/options", response_model=TackleOptionsDTO)
def get_tackle_options_endpoint(
    ctx: RequestContext = Depends(get_request_context),
) -> TackleOptionsDTO:
    """Return lakes, swims-by-lake, all swims, baits, and rigs in a single DB connection."""
    raw = get_tackle_options(db_path=ctx.active_db_path)
    return TackleOptionsDTO(
        lakes=list(raw["lakes"]),
        swims_by_lake=dict(raw["swims_by_lake"]),
        all_swims=list(raw["all_swims"]),
        baits=list(raw["baits"]),
        rigs=list(raw["rigs"]),
    )
