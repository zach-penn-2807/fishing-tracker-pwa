"""Pydantic v2 DTOs for the Demo-only frontend telemetry beacon endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from src.telemetry.store import MAX_ACTIVE_SECONDS, MAX_EVENTS_PER_BEACON

TelemetryBeaconEventType = Literal[
    "tab_view",
    "subtab_view",
    "banner_quick_jump",
]

TelemetryBeaconTarget = Literal[
    "log",
    "sessions",
    "explore",
    "conditions",
    "more",
    "explore:ask",
    "explore:stats",
    "explore:compare",
    "explore:filter",
    "explore:gallery",
    "banner:sessions",
    "banner:explore",
    "banner:conditions",
]


class TelemetryBeaconEventDTO(BaseModel):
    """Allowlisted client-side navigation event included in a beacon flush."""

    event_type: TelemetryBeaconEventType
    target: TelemetryBeaconTarget


class TelemetryBeaconRequest(BaseModel):
    """Bounded Demo-only dwell and navigation beacon payload."""

    active_seconds: int = Field(default=0, ge=0, le=MAX_ACTIVE_SECONDS)
    events: list[TelemetryBeaconEventDTO] = Field(
        default_factory=list,
        max_length=MAX_EVENTS_PER_BEACON,
    )
    referrer: str | None = Field(default=None, max_length=512)
    landing_path: str | None = Field(default=None, max_length=128)


class TelemetryBeaconResponseDTO(BaseModel):
    """Lightweight acknowledgement returned by POST /api/telemetry/beacon."""

    recorded: bool
