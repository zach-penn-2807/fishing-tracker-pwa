"""FastAPI router for Fishing Sessions and Swim Stints (``/api/sessions/*``, ``/api/stints/*``)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, status

from src.api.dependencies import (
    RequestContext,
    get_request_context,
    should_record_demo_telemetry,
)
from src.api.schemas.fishing import (
    CatchDTO,
    PaginatedSessionsDTO,
    SessionCreateRequest,
    SessionDeleteResponse,
    SessionDetailDTO,
    SessionEndRequest,
    SessionSummaryDTO,
    SessionUpdateRequest,
    StintDeleteResponse,
    SwimStintDTO,
    SwimStintUpdateRequest,
    SwitchSwimRequest,
)
from src.database.db import (
    count_sessions,
    end_session,
    get_active_session,
    get_all_sessions,
    get_session_by_id,
    get_session_stints,
    get_stint_by_id,
    query_catches,
    start_session,
    switch_swim,
    update_session,
    update_swim_stint,
)
from src.services.catch_service import (
    delete_session_with_media,
    delete_stint_with_media,
    format_iso_minute,
)

router = APIRouter(prefix="/api", tags=["sessions", "stints"])


def _is_earlier_timestamp(candidate_iso: str, baseline_iso: str) -> bool:
    """Compare two ISO-8601 timestamps safely, handling naive vs timezone-aware offsets."""
    cand_dt = datetime.fromisoformat(candidate_iso)
    base_dt = datetime.fromisoformat(baseline_iso)
    if (cand_dt.tzinfo is None) != (base_dt.tzinfo is None):
        cand_dt = cand_dt.replace(tzinfo=None)
        base_dt = base_dt.replace(tzinfo=None)
    return cand_dt < base_dt


def _default_now_iso(ctx: RequestContext) -> str:
    current = ctx.now if ctx.now is not None else datetime.now()
    if current.tzinfo is not None:
        current = current.replace(tzinfo=None)
    return format_iso_minute(current)


def _hydrate_session_detail(
    session_row: dict[str, Any],
    *,
    db_path: Path,
) -> SessionDetailDTO:
    """Build a complete SessionDetailDTO (session + active stint + all stints + catches)."""
    session_id = int(session_row["id"])
    stints_raw = get_session_stints(session_id, db_path=db_path)
    catches_raw = query_catches(session_id=session_id, db_path=db_path)

    stint_dtos = [SwimStintDTO.from_row(st) for st in stints_raw]
    active_stint: SwimStintDTO | None = None
    if session_row.get("end_time") is None:
        active_stint = next(
            (st for st in reversed(stint_dtos) if st.ended_at is None),
            None,
        )

    return SessionDetailDTO(
        id=session_id,
        lake_name=str(session_row["lake_name"]),
        start_time=str(session_row["start_time"]),
        end_time=session_row.get("end_time"),
        notes=str(session_row.get("notes") or ""),
        active_stint=active_stint,
        stints=stint_dtos,
        catches=[CatchDTO.from_row(c) for c in catches_raw],
    )


@router.get("/sessions", response_model=PaginatedSessionsDTO)
def list_sessions(
    lake_name: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> PaginatedSessionsDTO:
    """List enriched fishing session summary cards newest first with mobile pagination."""
    rows = get_all_sessions(
        db_path=ctx.active_db_path,
        lake_name=lake_name,
        limit=limit,
        offset=offset,
    )
    total = count_sessions(lake_name=lake_name, db_path=ctx.active_db_path)
    items = [SessionSummaryDTO.from_row(row) for row in rows]
    return PaginatedSessionsDTO(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.get("/sessions/active", response_model=SessionDetailDTO | None)
def get_active_session_detail(
    ctx: RequestContext = Depends(get_request_context),
) -> SessionDetailDTO | None:
    """Return the active session with stints and catches in 1 round-trip, or null when idle."""
    active = get_active_session(db_path=ctx.active_db_path)
    if active is None:
        return None
    return _hydrate_session_detail(active, db_path=ctx.active_db_path)


@router.post(
    "/sessions",
    response_model=SessionDetailDTO,
    status_code=status.HTTP_201_CREATED,
)
def create_session(
    payload: SessionCreateRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> SessionDetailDTO:
    """Start a new fishing session and initial swim stint (auto-closing any prior active session)."""
    start_ts = payload.start_time or _default_now_iso(ctx)
    session_id = start_session(
        lake_name=payload.lake_name,
        starting_swim=payload.starting_swim,
        start_time=start_ts,
        notes=payload.notes,
        db_path=ctx.active_db_path,
    )
    created = get_session_by_id(session_id, db_path=ctx.active_db_path)
    assert created is not None
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "session_started",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            now=ctx.now,
        )
    return _hydrate_session_detail(created, db_path=ctx.active_db_path)


@router.get("/sessions/{session_id}", response_model=SessionDetailDTO)
def get_session_detail(
    session_id: int,
    ctx: RequestContext = Depends(get_request_context),
) -> SessionDetailDTO:
    """Return a single session hydrated with all chronological swim stints and catches."""
    session_row = get_session_by_id(session_id, db_path=ctx.active_db_path)
    if session_row is None:
        raise LookupError(f"Session {session_id} not found.")
    return _hydrate_session_detail(session_row, db_path=ctx.active_db_path)


@router.patch("/sessions/{session_id}", response_model=SessionDetailDTO)
def patch_session(
    session_id: int,
    payload: SessionUpdateRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> SessionDetailDTO:
    """Partially update session metadata; explicit null on end_time reopens the session."""
    existing = get_session_by_id(session_id, db_path=ctx.active_db_path)
    if existing is None:
        raise LookupError(f"Session {session_id} not found.")

    fields = payload.model_fields_set
    if "lake_name" in fields:
        if payload.lake_name is None or not payload.lake_name.strip():
            raise ValueError("Lake name cannot be empty.")
        final_lake = payload.lake_name.strip()
    else:
        final_lake = str(existing["lake_name"])

    if "start_time" in fields:
        if payload.start_time is None:
            raise ValueError("start_time cannot be null.")
        final_start = payload.start_time
    else:
        final_start = str(existing["start_time"])

    final_end = payload.end_time if "end_time" in fields else existing.get("end_time")
    if final_end is not None and _is_earlier_timestamp(final_end, final_start):
        raise ValueError("End time cannot be earlier than start time.")

    if "notes" in fields:
        final_notes = payload.notes if payload.notes is not None else ""
    else:
        final_notes = str(existing.get("notes") or "")

    updated = update_session(
        session_id=session_id,
        lake_name=final_lake,
        start_time=final_start,
        end_time=final_end,
        notes=final_notes,
        db_path=ctx.active_db_path,
    )
    return _hydrate_session_detail(updated, db_path=ctx.active_db_path)


@router.post("/sessions/{session_id}/end", response_model=SessionDetailDTO)
def end_session_endpoint(
    session_id: int,
    payload: SessionEndRequest | None = None,
    ctx: RequestContext = Depends(get_request_context),
) -> SessionDetailDTO:
    """Close an active session and its open swim stint (idempotent if already ended)."""
    existing = get_session_by_id(session_id, db_path=ctx.active_db_path)
    if existing is None:
        raise LookupError(f"Session {session_id} not found.")

    if existing.get("end_time") is not None:
        return _hydrate_session_detail(existing, db_path=ctx.active_db_path)

    end_ts = (payload.end_time if payload is not None and payload.end_time else None) or (
        _default_now_iso(ctx)
    )
    if _is_earlier_timestamp(end_ts, str(existing["start_time"])):
        raise ValueError("End time cannot be earlier than start time.")

    end_session(session_id, end_time=end_ts, db_path=ctx.active_db_path)
    updated = get_session_by_id(session_id, db_path=ctx.active_db_path)
    assert updated is not None
    return _hydrate_session_detail(updated, db_path=ctx.active_db_path)


@router.delete("/sessions/{session_id}", response_model=SessionDeleteResponse)
def delete_session_endpoint(
    session_id: int,
    ctx: RequestContext = Depends(get_request_context),
) -> SessionDeleteResponse:
    """Delete a session, its child stints and catches, and clean up orphaned photos post-commit."""
    result = delete_session_with_media(
        session_id,
        db_path=ctx.active_db_path,
        **ctx.media_kwargs(),
    )
    return SessionDeleteResponse(
        session_id=result.session_id,
        sessions_deleted=result.sessions_deleted,
        swim_stints_deleted=result.swim_stints_deleted,
        catches_deleted=result.catches_deleted,
        deleted_photos=result.deleted_photos,
    )


@router.post(
    "/sessions/{session_id}/stints/switch",
    response_model=SwimStintDTO,
    status_code=status.HTTP_201_CREATED,
)
def switch_swim_endpoint(
    session_id: int,
    payload: SwitchSwimRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> SwimStintDTO:
    """Close the active session's current swim stint and open a new swim stint."""
    existing = get_session_by_id(session_id, db_path=ctx.active_db_path)
    if existing is None:
        raise LookupError(f"Session {session_id} not found.")
    if existing.get("end_time") is not None:
        raise ValueError(f"Cannot switch swims on ended session {session_id}.")

    switch_ts = payload.switched_at or _default_now_iso(ctx)
    stint_id = switch_swim(
        session_id=session_id,
        new_swim_name=payload.new_swim_name,
        switched_at=switch_ts,
        db_path=ctx.active_db_path,
    )
    created = get_stint_by_id(stint_id, db_path=ctx.active_db_path)
    assert created is not None
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "swim_switched",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            now=ctx.now,
        )
    return SwimStintDTO.from_row(created)


@router.patch("/stints/{stint_id}", response_model=SwimStintDTO)
def patch_stint(
    stint_id: int,
    payload: SwimStintUpdateRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> SwimStintDTO:
    """Partially update a swim stint; explicit null on ended_at reopens the stint."""
    existing = get_stint_by_id(stint_id, db_path=ctx.active_db_path)
    if existing is None:
        raise LookupError(f"Swim stint {stint_id} not found.")

    fields = payload.model_fields_set
    if "swim_name" in fields:
        if payload.swim_name is None or not payload.swim_name.strip():
            raise ValueError("Swim name cannot be empty.")
        final_swim = payload.swim_name.strip()
    else:
        final_swim = str(existing["swim_name"])

    if "started_at" in fields:
        if payload.started_at is None:
            raise ValueError("started_at cannot be null.")
        final_start = payload.started_at
    else:
        final_start = str(existing["started_at"])

    final_end = payload.ended_at if "ended_at" in fields else existing.get("ended_at")
    if final_end is not None and _is_earlier_timestamp(final_end, final_start):
        raise ValueError("Stint end time cannot be earlier than start time.")

    updated = update_swim_stint(
        stint_id=stint_id,
        swim_name=final_swim,
        started_at=final_start,
        ended_at=final_end,
        db_path=ctx.active_db_path,
    )
    return SwimStintDTO.from_row(updated)


@router.delete("/stints/{stint_id}", response_model=StintDeleteResponse)
def delete_stint_endpoint(
    stint_id: int,
    ctx: RequestContext = Depends(get_request_context),
) -> StintDeleteResponse:
    """Delete a swim stint, its catches, and orphaned photos (reopening previous stint if active)."""
    result = delete_stint_with_media(
        stint_id,
        db_path=ctx.active_db_path,
        **ctx.media_kwargs(),
    )
    return StintDeleteResponse(
        deleted_stint_id=result.deleted_stint_id,
        session_id=result.session_id,
        was_active=result.was_active,
        catches_deleted=result.catches_deleted,
        reopened_previous_stint=(
            SwimStintDTO.from_row(result.restored_stint)
            if result.restored_stint is not None
            else None
        ),
        deleted_photos=result.deleted_photos,
    )
