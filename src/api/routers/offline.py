"""FastAPI router for the native HTTP Offline Sync Bridge (``/api/offline/*``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.api.dependencies import RequestContext, get_request_context, require_non_demo
from src.api.schemas.dev_tools import (
    OfflineContextResponseDTO,
    OfflineContextSnapshotDTO,
    OfflineSyncRequest,
    OfflineSyncResponseDTO,
    WeightUnit,
)
from src.utils.offline_sync import build_offline_context_snapshot, sync_offline_queue

router = APIRouter(prefix="/api/offline", tags=["offline"])


@router.get("/context", response_model=OfflineContextResponseDTO)
def get_offline_context(
    primary_unit: WeightUnit = "lb",
    ctx: RequestContext = Depends(get_request_context),
) -> OfflineContextResponseDTO:
    """Return a lightweight offline snapshot for Live/Test, or enabled=False in Demo Mode."""
    if ctx.is_demo_mode:
        return OfflineContextResponseDTO(enabled=False, context=None)

    snapshot = build_offline_context_snapshot(
        db_path=ctx.active_db_path,
        primary_unit=primary_unit,
        now=ctx.now,
    )
    return OfflineContextResponseDTO(
        enabled=True,
        context=OfflineContextSnapshotDTO.from_snapshot(snapshot),
    )


@router.post("/sync", response_model=OfflineSyncResponseDTO)
def post_offline_sync(
    payload: OfflineSyncRequest,
    ctx: RequestContext = Depends(require_non_demo),
) -> OfflineSyncResponseDTO:
    """Replay queued bankside offline events chronologically with per-item failure isolation."""
    report = sync_offline_queue(
        payload.events,
        db_path=ctx.active_db_path,
        now=ctx.now,
        opener=ctx.weather_opener,
    )
    return OfflineSyncResponseDTO.from_report(report)
