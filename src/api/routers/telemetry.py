"""Lightweight, Demo-only telemetry beacon endpoint (``POST /api/telemetry/beacon``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.api.dependencies import (
    AuthRequestContext,
    get_auth_request_context,
    should_record_demo_telemetry,
)
from src.api.schemas.telemetry import (
    TelemetryBeaconRequest,
    TelemetryBeaconResponseDTO,
)
from src.telemetry.store import normalize_landing_path

router = APIRouter(prefix="/api", tags=["telemetry"])


@router.post("/telemetry/beacon", response_model=TelemetryBeaconResponseDTO)
def post_telemetry_beacon(
    payload: TelemetryBeaconRequest,
    ctx: AuthRequestContext = Depends(get_auth_request_context),
) -> TelemetryBeaconResponseDTO:
    """Record active-visible dwell time and allowlisted tab events for an existing Demo visit.

    Uses ``get_auth_request_context`` so it never provisions a new Demo SQLite sandbox on disk.
    """
    if not should_record_demo_telemetry(ctx):
        return TelemetryBeaconResponseDTO(recorded=False)

    assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
    allowed, _retry_after = ctx.session_store.consume_demo_telemetry_budget(
        ctx.client_ip,
        now=ctx.now,
    )
    if not allowed:
        return TelemetryBeaconResponseDTO(recorded=False)

    events = [(ev.event_type, ev.target) for ev in payload.events]
    landing = normalize_landing_path(payload.landing_path)
    referrer = payload.referrer or ctx.referrer_header or None
    self_hosts = (ctx.request_host,) if ctx.request_host else ()

    recorded = ctx.telemetry_store.record_beacon(
        ctx.demo_session_id,
        client_ip=ctx.client_ip,
        user_agent=ctx.user_agent,
        active_seconds=payload.active_seconds,
        events=events,
        referrer=referrer,
        landing_path=landing,
        self_hosts=self_hosts,
        now=ctx.now,
    )
    return TelemetryBeaconResponseDTO(recorded=recorded)
