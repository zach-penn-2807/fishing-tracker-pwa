"""Strict Pydantic v2 request/response DTOs for Sessions, Swim Stints, Catches & Tackle."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

CarpType = Literal["Mirror", "Common"]
RodPosition = Literal["Left", "Middle", "Right"]


def validate_iso_timestamp(value: str, *, field_name: str = "timestamp") -> str:
    """Validate and trim an ISO-8601 timestamp string."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    try:
        datetime.fromisoformat(cleaned)
    except ValueError as err:
        raise ValueError(f"Invalid ISO-8601 {field_name}: {value!r}") from err
    return cleaned


def _reject_bool_int(value: Any, *, field_name: str) -> Any:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, not a boolean.")
    return value


def _clean_required_text(value: str, *, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    return cleaned


# --- Core Domain Record DTOs ---


class SwimStintDTO(BaseModel):
    """Canonical representation of a time-bounded swim stint within a session."""

    id: int
    session_id: int
    swim_name: str
    started_at: str
    ended_at: str | None = None

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> SwimStintDTO:
        return cls(
            id=int(row["id"]),
            session_id=int(row["session_id"]),
            swim_name=str(row["swim_name"]),
            started_at=str(row["started_at"]),
            ended_at=row.get("ended_at"),
        )


class CatchDTO(BaseModel):
    """Canonical representation of a single carp catch record (weights in integer grams)."""

    id: int
    session_id: int
    swim_stint_id: int | None = None
    lake_name: str
    swim_name: str
    carp_type: CarpType
    rod: RodPosition
    weight_grams: int
    caught_at: str
    moon_illumination_pct: float
    moon_phase: str
    description: str = ""
    notes: str = ""
    bait: str | None = None
    rig: str | None = None
    air_pressure_hpa: float | None = None
    pressure_trend: str | None = None
    wind_direction: str | None = None
    wind_speed_mph: float | None = None
    temperature_c: float | None = None
    photo_key: str | None = None
    moonrise_at: str | None = None
    moonset_at: str | None = None

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> CatchDTO:
        stint_raw = row.get("swim_stint_id")
        return cls(
            id=int(row["id"]),
            session_id=int(row["session_id"]),
            swim_stint_id=int(stint_raw) if stint_raw is not None else None,
            lake_name=str(row["lake_name"]),
            swim_name=str(row["swim_name"]),
            carp_type=row["carp_type"],
            rod=row["rod"],
            weight_grams=int(row["weight_grams"]),
            caught_at=str(row["caught_at"]),
            moon_illumination_pct=float(row["moon_illumination_pct"]),
            moon_phase=str(row["moon_phase"]),
            description=str(row.get("description") or ""),
            notes=str(row.get("notes") or ""),
            bait=row.get("bait"),
            rig=row.get("rig"),
            air_pressure_hpa=(
                float(row["air_pressure_hpa"]) if row.get("air_pressure_hpa") is not None else None
            ),
            pressure_trend=row.get("pressure_trend"),
            wind_direction=row.get("wind_direction"),
            wind_speed_mph=(
                float(row["wind_speed_mph"]) if row.get("wind_speed_mph") is not None else None
            ),
            temperature_c=(
                float(row["temperature_c"]) if row.get("temperature_c") is not None else None
            ),
            photo_key=row.get("photo_key"),
            moonrise_at=row.get("moonrise_at"),
            moonset_at=row.get("moonset_at"),
        )


class SessionSummaryDTO(BaseModel):
    """Enriched mobile summary card for paginated session listings."""

    id: int
    lake_name: str
    start_time: str
    end_time: str | None = None
    notes: str = ""
    total_catches: int = 0
    mirror_count: int = 0
    common_count: int = 0
    pb_weight_grams: int | None = None
    photo_count: int = 0
    swims_fished: int = 0

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> SessionSummaryDTO:
        pb_raw = row.get("pb_weight_grams")
        return cls(
            id=int(row["id"]),
            lake_name=str(row["lake_name"]),
            start_time=str(row["start_time"]),
            end_time=row.get("end_time"),
            notes=str(row.get("notes") or ""),
            total_catches=int(row.get("total_catches") or 0),
            mirror_count=int(row.get("mirror_count") or 0),
            common_count=int(row.get("common_count") or 0),
            pb_weight_grams=int(pb_raw) if pb_raw is not None else None,
            photo_count=int(row.get("photo_count") or 0),
            swims_fished=int(row.get("swims_fished") or 0),
        )


class SessionDetailDTO(BaseModel):
    """Single-round-trip hydrated session payload with stints and catches."""

    id: int
    lake_name: str
    start_time: str
    end_time: str | None = None
    notes: str = ""
    active_stint: SwimStintDTO | None = None
    stints: list[SwimStintDTO] = Field(default_factory=list)
    catches: list[CatchDTO] = Field(default_factory=list)


class PaginatedSessionsDTO(BaseModel):
    """Paginated response envelope for ``GET /api/sessions``."""

    items: list[SessionSummaryDTO]
    total: int
    limit: int
    offset: int
    has_more: bool


class PaginatedCatchesDTO(BaseModel):
    """Paginated response envelope for ``GET /api/catches``."""

    items: list[CatchDTO]
    total: int
    limit: int
    offset: int
    has_more: bool


class TackleOptionsDTO(BaseModel):
    """Single-connection autocomplete bundle returned by ``GET /api/tackle/options``."""

    lakes: list[str]
    swims_by_lake: dict[str, list[str]]
    all_swims: list[str]
    baits: list[str]
    rigs: list[str]


# --- Session & Swim Stint Request / Mutation DTOs ---


class SessionCreateRequest(BaseModel):
    """Request payload for ``POST /api/sessions``."""

    lake_name: str
    starting_swim: str
    start_time: str | None = None
    notes: str = ""

    @field_validator("lake_name")
    @classmethod
    def _validate_lake_name(cls, value: str) -> str:
        return _clean_required_text(value, field_name="lake_name")

    @field_validator("starting_swim")
    @classmethod
    def _validate_starting_swim(cls, value: str) -> str:
        return _clean_required_text(value, field_name="starting_swim")

    @field_validator("start_time")
    @classmethod
    def _validate_start_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="start_time")


class SessionUpdateRequest(BaseModel):
    """Partial update payload for ``PATCH /api/sessions/{session_id}``.

    Omitted fields preserve existing DB values; explicit ``null`` on ``end_time`` reopens the session.
    """

    lake_name: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    notes: str | None = None

    @field_validator("start_time")
    @classmethod
    def _validate_start_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="start_time")

    @field_validator("end_time")
    @classmethod
    def _validate_end_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="end_time")


class SessionEndRequest(BaseModel):
    """Optional timestamp payload for ``POST /api/sessions/{session_id}/end``."""

    end_time: str | None = None

    @field_validator("end_time")
    @classmethod
    def _validate_end_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="end_time")


class SessionDeleteResponse(BaseModel):
    """Cascade deletion summary returned by ``DELETE /api/sessions/{session_id}``."""

    session_id: int
    sessions_deleted: int
    swim_stints_deleted: int
    catches_deleted: int
    deleted_photos: int


class SwitchSwimRequest(BaseModel):
    """Request payload for ``POST /api/sessions/{session_id}/stints/switch``."""

    new_swim_name: str
    switched_at: str | None = None

    @field_validator("new_swim_name")
    @classmethod
    def _validate_swim_name(cls, value: str) -> str:
        return _clean_required_text(value, field_name="new_swim_name")

    @field_validator("switched_at")
    @classmethod
    def _validate_switched_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="switched_at")


class SwimStintUpdateRequest(BaseModel):
    """Partial update payload for ``PATCH /api/stints/{stint_id}``.

    Omitted fields preserve existing DB values; explicit ``null`` on ``ended_at`` reopens the stint.
    """

    swim_name: str | None = None
    started_at: str | None = None
    ended_at: str | None = None

    @field_validator("started_at")
    @classmethod
    def _validate_started_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="started_at")

    @field_validator("ended_at")
    @classmethod
    def _validate_ended_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="ended_at")


class StintDeleteResponse(BaseModel):
    """Cascade deletion summary returned by ``DELETE /api/stints/{stint_id}``."""

    deleted_stint_id: int
    session_id: int
    was_active: bool
    catches_deleted: int
    reopened_previous_stint: SwimStintDTO | None = None
    deleted_photos: int


# --- Catch Request / Mutation DTOs ---


class CatchCreateRequest(BaseModel):
    """Request payload for ``POST /api/catches`` (canonical integer grams)."""

    session_id: int = Field(..., gt=0)
    lake_name: str | None = None
    swim_name: str | None = None
    carp_type: CarpType
    rod: RodPosition
    weight_grams: int = Field(..., gt=0)
    caught_at: str | None = None
    swim_stint_id: int | None = Field(default=None, gt=0)
    confirm_stint_id: int | None = Field(default=None, gt=0)
    description: str = ""
    notes: str = ""
    bait: str | None = None
    rig: str | None = None
    photo_key: str | None = None

    @field_validator("session_id", "weight_grams", "swim_stint_id", "confirm_stint_id", mode="before")
    @classmethod
    def _no_bool_ints(cls, value: Any, info: Any) -> Any:
        return _reject_bool_int(value, field_name=info.field_name)

    @field_validator("caught_at")
    @classmethod
    def _validate_caught_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="caught_at")

    @model_validator(mode="after")
    def _validate_swim_or_confirm_stint(self) -> CatchCreateRequest:
        clean_swim = self.swim_name.strip() if isinstance(self.swim_name, str) else ""
        if not clean_swim and self.confirm_stint_id is None:
            raise ValueError("swim_name is required unless confirm_stint_id is provided.")
        self.swim_name = clean_swim
        return self


class CatchUpdateRequest(BaseModel):
    """Partial sentinel-safe update payload for ``PATCH /api/catches/{catch_id}``."""

    carp_type: CarpType | None = None
    rod: RodPosition | None = None
    weight_grams: int | None = Field(default=None, gt=0)
    swim_name: str | None = None
    caught_at: str | None = None
    description: str | None = None
    notes: str | None = None
    swim_stint_id: int | None = Field(default=None, gt=0)
    bait: str | None = None
    rig: str | None = None
    photo_key: str | None = None
    remove_photo: bool = False

    @field_validator("weight_grams", "swim_stint_id", mode="before")
    @classmethod
    def _no_bool_ints(cls, value: Any, info: Any) -> Any:
        return _reject_bool_int(value, field_name=info.field_name)

    @field_validator("caught_at")
    @classmethod
    def _validate_caught_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iso_timestamp(value, field_name="caught_at")


class CatchMutationResponse(BaseModel):
    """Structured outcome returned by ``POST /api/catches`` and ``PATCH /api/catches/{catch_id}``."""

    catch: CatchDTO
    stint_mismatch: SwimStintDTO | None = None
    notices: list[str] = Field(default_factory=list)
    deleted_photos: int = 0


class CatchDeleteResponse(BaseModel):
    """Deletion summary returned by ``DELETE /api/catches/{catch_id}``."""

    catch_id: int
    deleted_rows: int
    deleted_photos: int
