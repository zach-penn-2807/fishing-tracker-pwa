"""Strict Pydantic v2 request/response DTOs for Private Catch Photos, Conditions & Lake Locations."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import UTC
from typing import Any

from pydantic import BaseModel, Field, field_validator

from src.services.lake_service import format_lunar_time_utc
from src.utils.conditions import ConditionsReport, SpawningEstimate
from src.utils.media import PROCESSED_CONTENT_TYPE


def _clean_required_text(value: str, *, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    return cleaned


def _validate_finite_float(value: Any, *, field_name: str) -> Any:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a number, not a boolean.")
    if isinstance(value, (int, float)) and not math.isfinite(float(value)):
        raise ValueError(f"{field_name} must be a finite number.")
    return value


# --- Private Catch Photos DTOs ---


class PhotoUploadResponseDTO(BaseModel):
    """Response payload returned by ``POST /api/photos`` after WebP processing and storage."""

    photo_key: str
    url: str
    content_type: str = PROCESSED_CONTENT_TYPE


class PhotoDeleteResponseDTO(BaseModel):
    """Response payload returned by ``DELETE /api/photos/{photo_key}``."""

    photo_key: str
    deleted: bool


# --- Lake Locations DTOs ---


class LakeLocationDTO(BaseModel):
    """Privacy-rounded (~1.1 km) coordinates stored for a lake."""

    lake: str
    latitude: float
    longitude: float

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> LakeLocationDTO:
        return cls(
            lake=str(row["lake"]),
            latitude=float(row["latitude"]),
            longitude=float(row["longitude"]),
        )


class ConditionsLakeOptionDTO(BaseModel):
    """Merged lake option returned by ``GET /api/conditions/lakes``."""

    lake: str
    configured: bool
    latitude: float | None = None
    longitude: float | None = None


class ConditionsLakesResponseDTO(BaseModel):
    """Envelope listing all known lakes and whether coordinates are configured."""

    lakes: list[ConditionsLakeOptionDTO]


class LakeLocationPostcodeRequest(BaseModel):
    """Request payload for ``PUT /api/lakes/locations/postcode``."""

    lake: str
    postcode: str

    @field_validator("lake")
    @classmethod
    def _validate_lake(cls, value: str) -> str:
        return _clean_required_text(value, field_name="lake")

    @field_validator("postcode")
    @classmethod
    def _validate_postcode(cls, value: str) -> str:
        return _clean_required_text(value, field_name="postcode")


class LakeLocationManualRequest(BaseModel):
    """Request payload for ``PUT /api/lakes/locations/manual``."""

    lake: str
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)

    @field_validator("lake")
    @classmethod
    def _validate_lake(cls, value: str) -> str:
        return _clean_required_text(value, field_name="lake")

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _validate_coords(cls, value: Any, info: Any) -> Any:
        return _validate_finite_float(value, field_name=info.field_name)


class LakeLocationDeleteResponseDTO(BaseModel):
    """Response payload returned by ``DELETE /api/lakes/locations/{lake}``."""

    lake: str
    deleted_rows: int


# --- Conditions & Spawning Radar DTOs ---


class SpawningEstimateDTO(BaseModel):
    """Transparent UK carp spawning likelihood estimate."""

    likelihood: str
    score: int | None = None
    rolling_5d_temp_c: float | None = None
    factors: list[str]
    disclaimer: str

    @classmethod
    def from_estimate(cls, estimate: SpawningEstimate) -> SpawningEstimateDTO:
        return cls(
            likelihood=estimate.likelihood,
            score=estimate.score,
            rolling_5d_temp_c=estimate.rolling_5d_temp_c,
            factors=list(estimate.factors),
            disclaimer=estimate.disclaimer,
        )


class ConditionsReportDTO(BaseModel):
    """Live/forecast weather, offline lunar astronomy, and spawning estimate snapshot."""

    target_dt_utc: str
    weather_available: bool
    air_pressure_hpa: float | None = None
    pressure_trend: str | None = None
    wind_direction: str | None = None
    wind_speed_mph: float | None = None
    temperature_c: float | None = None
    moon_illumination_pct: float
    moon_phase: str
    moonrise_at: str | None = None
    moonset_at: str | None = None
    moonrise_label: str
    moonset_label: str
    spawning: SpawningEstimateDTO

    @classmethod
    def from_report(cls, report: ConditionsReport) -> ConditionsReportDTO:
        dt_utc = report.target_dt_utc.astimezone(UTC)
        return cls(
            target_dt_utc=dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            weather_available=report.weather_available,
            air_pressure_hpa=report.air_pressure_hpa,
            pressure_trend=report.pressure_trend,
            wind_direction=report.wind_direction,
            wind_speed_mph=report.wind_speed_mph,
            temperature_c=report.temperature_c,
            moon_illumination_pct=report.moon_illumination_pct,
            moon_phase=report.moon_phase,
            moonrise_at=report.moonrise_at,
            moonset_at=report.moonset_at,
            moonrise_label=format_lunar_time_utc(report.moonrise_at),
            moonset_label=format_lunar_time_utc(report.moonset_at),
            spawning=SpawningEstimateDTO.from_estimate(report.spawning),
        )


class ConditionsResponseDTO(BaseModel):
    """Response envelope returned by ``GET /api/conditions``."""

    lake: str
    day_offset: int
    day_label: str
    configured: bool
    location: LakeLocationDTO | None = None
    report: ConditionsReportDTO | None = None
