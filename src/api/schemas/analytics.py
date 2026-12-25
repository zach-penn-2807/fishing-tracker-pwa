"""Strict Pydantic v2 request/response DTOs for Headless Analytics, Compare A vs B & Gemini NLQ."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from src.api.schemas.fishing import CatchDTO
from src.services.analytics_service import (
    ComparisonMode,
    ComparisonSide,
    ComparisonSummary,
)
from src.utils.analytics import (
    AnalyticsSnapshot,
    BaitRigCell,
    CategoryStat,
    EffortSummary,
    HourlyBiteBucket,
    PBPoint,
)

WeightUnit = Literal["lb", "kg"]


def _reject_bool_int(value: Any, *, field_name: str) -> Any:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, not a boolean.")
    return value


def _clean_required_text(value: str, *, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    return cleaned


# --- Headless Analytics Snapshot DTOs ---


class EffortSummaryDTO(BaseModel):
    """Closed-interval effort KPIs paired with overall canonical-gram catch totals."""

    total_catches: int
    mirror_count: int
    common_count: int
    personal_best_grams: int
    average_weight_grams: int
    total_sessions: int
    closed_sessions: int
    open_sessions_excluded: int
    blank_sessions: int
    blank_rate_pct: float | None = None
    total_hours_fished: float
    closed_session_catches: int
    hours_per_fish: float | None = None

    @classmethod
    def from_summary(cls, summary: EffortSummary) -> EffortSummaryDTO:
        return cls(
            total_catches=int(summary.total_catches),
            mirror_count=int(summary.mirror_count),
            common_count=int(summary.common_count),
            personal_best_grams=int(summary.personal_best_grams),
            average_weight_grams=int(summary.average_weight_grams),
            total_sessions=int(summary.total_sessions),
            closed_sessions=int(summary.closed_sessions),
            open_sessions_excluded=int(summary.open_sessions_excluded),
            blank_sessions=int(summary.blank_sessions),
            blank_rate_pct=summary.blank_rate_pct,
            total_hours_fished=float(summary.total_hours_fished),
            closed_session_catches=int(summary.closed_session_catches),
            hours_per_fish=summary.hours_per_fish,
        )


class CategoryStatDTO(BaseModel):
    """Reusable breakdown row for swims, rods, baits, rigs, weather, and moon phases."""

    label: str
    catches: int
    mirrors: int
    commons: int
    max_grams: int
    avg_grams: int
    hours_fished: float | None = None
    hours_per_fish: float | None = None

    @classmethod
    def from_stat(cls, stat: CategoryStat) -> CategoryStatDTO:
        return cls(
            label=stat.label,
            catches=int(stat.catches),
            mirrors=int(stat.mirrors),
            commons=int(stat.commons),
            max_grams=int(stat.max_grams),
            avg_grams=int(stat.avg_grams),
            hours_fished=stat.hours_fished,
            hours_per_fish=stat.hours_per_fish,
        )


class PBPointDTO(BaseModel):
    """Chronological Personal Best milestone in canonical integer grams."""

    caught_at: str
    weight_grams: int
    carp_type: str
    lake_name: str
    swim_name: str

    @classmethod
    def from_point(cls, point: PBPoint) -> PBPointDTO:
        return cls(
            caught_at=point.caught_at,
            weight_grams=int(point.weight_grams),
            carp_type=point.carp_type,
            lake_name=point.lake_name,
            swim_name=point.swim_name,
        )


class HourlyBiteBucketDTO(BaseModel):
    """Catch count for one UK local hour-of-day bucket (0–23)."""

    hour: int = Field(..., ge=0, le=23)
    catches: int = Field(..., ge=0)

    @classmethod
    def from_bucket(cls, bucket: HourlyBiteBucket) -> HourlyBiteBucketDTO:
        return cls(hour=int(bucket.hour), catches=int(bucket.catches))


class BaitRigCellDTO(BaseModel):
    """Aggregated performance for one named (bait, rig) tackle pairing."""

    bait: str
    rig: str
    catches: int
    max_grams: int
    avg_grams: int

    @classmethod
    def from_cell(cls, cell: BaitRigCell) -> BaitRigCellDTO:
        return cls(
            bait=cell.bait,
            rig=cell.rig,
            catches=int(cell.catches),
            max_grams=int(cell.max_grams),
            avg_grams=int(cell.avg_grams),
        )


class AnalyticsSnapshotDTO(BaseModel):
    """Complete JSON analytics payload returned by ``GET /api/analytics/snapshot``."""

    lake_scope: str | None = None
    summary: EffortSummaryDTO
    pb_progression: list[PBPointDTO]
    hourly_bites_uk: list[HourlyBiteBucketDTO]
    weight_grams_list: list[int]
    swim_efficiency: list[CategoryStatDTO]
    rod_breakdown: list[CategoryStatDTO]
    bait_leaderboard: list[CategoryStatDTO]
    rig_leaderboard: list[CategoryStatDTO]
    bait_rig_matrix: list[BaitRigCellDTO]
    pressure_trend_breakdown: list[CategoryStatDTO]
    wind_direction_breakdown: list[CategoryStatDTO]
    moon_phase_breakdown: list[CategoryStatDTO]

    @classmethod
    def from_snapshot(cls, snapshot: AnalyticsSnapshot) -> AnalyticsSnapshotDTO:
        return cls(
            lake_scope=snapshot.lake_scope,
            summary=EffortSummaryDTO.from_summary(snapshot.summary),
            pb_progression=[PBPointDTO.from_point(pt) for pt in snapshot.pb_progression],
            hourly_bites_uk=[HourlyBiteBucketDTO.from_bucket(b) for b in snapshot.hourly_bites_uk],
            weight_grams_list=[int(w) for w in snapshot.weight_grams_list],
            swim_efficiency=[CategoryStatDTO.from_stat(s) for s in snapshot.swim_efficiency],
            rod_breakdown=[CategoryStatDTO.from_stat(s) for s in snapshot.rod_breakdown],
            bait_leaderboard=[CategoryStatDTO.from_stat(s) for s in snapshot.bait_leaderboard],
            rig_leaderboard=[CategoryStatDTO.from_stat(s) for s in snapshot.rig_leaderboard],
            bait_rig_matrix=[BaitRigCellDTO.from_cell(c) for c in snapshot.bait_rig_matrix],
            pressure_trend_breakdown=[
                CategoryStatDTO.from_stat(s) for s in snapshot.pressure_trend_breakdown
            ],
            wind_direction_breakdown=[
                CategoryStatDTO.from_stat(s) for s in snapshot.wind_direction_breakdown
            ],
            moon_phase_breakdown=[
                CategoryStatDTO.from_stat(s) for s in snapshot.moon_phase_breakdown
            ],
        )


# --- Compare A vs B DTOs ---


class RodSplitDTO(BaseModel):
    """Catch breakdown for a single rod position."""

    total: int
    mirrors: int
    commons: int


class ComparisonSideDTO(BaseModel):
    """Canonical integer-gram metrics and effort-safe KPIs for one side of Compare A vs B."""

    label: str
    value: str
    total: int
    mirrors: int
    commons: int
    max_grams: int
    avg_grams: int
    rods: dict[str, RodSplitDTO]
    effort_safe: bool = False
    closed_sessions: int | None = None
    blank_rate_pct: float | None = None
    hours_fished: float | None = None
    hours_per_fish: float | None = None

    @classmethod
    def from_side(cls, side: ComparisonSide) -> ComparisonSideDTO:
        return cls(
            label=side.label,
            value=side.value,
            total=int(side.total),
            mirrors=int(side.mirrors),
            commons=int(side.commons),
            max_grams=int(side.max_grams),
            avg_grams=int(side.avg_grams),
            rods={
                rod: RodSplitDTO(
                    total=int(info["total"]),
                    mirrors=int(info["mirrors"]),
                    commons=int(info["commons"]),
                )
                for rod, info in side.rods.items()
            },
            effort_safe=bool(side.effort_safe),
            closed_sessions=side.closed_sessions,
            blank_rate_pct=side.blank_rate_pct,
            hours_fished=side.hours_fished,
            hours_per_fish=side.hours_per_fish,
        )


class ComparisonResponseDTO(BaseModel):
    """Structured A vs B comparison payload returned by ``GET /api/analytics/compare``."""

    mode: ComparisonMode
    lake_scope: str | None = None
    side_a: ComparisonSideDTO
    side_b: ComparisonSideDTO

    @classmethod
    def from_summary(cls, summary: ComparisonSummary) -> ComparisonResponseDTO:
        return cls(
            mode=summary.mode,
            lake_scope=summary.lake_scope,
            side_a=ComparisonSideDTO.from_side(summary.side_a),
            side_b=ComparisonSideDTO.from_side(summary.side_b),
        )


# --- Natural Language Query (NLQ) & Presets DTOs ---


class NLQPresetDTO(BaseModel):
    """Metadata for one of the 5 zero-API-call offline starter presets."""

    id: str
    label: str
    aggregation_intent: str
    recommended_chart: str


class NLQPresetsResponseDTO(BaseModel):
    """Envelope returned by ``GET /api/nlq/presets``."""

    presets: list[NLQPresetDTO]
    demo_nlq_remaining: int | None = None
    demo_nlq_max_questions: int


class NLQPresetRunRequest(BaseModel):
    """Optional request body for ``POST /api/nlq/presets/{preset_id}``."""

    primary_unit: WeightUnit = "lb"
    max_catches: int = Field(default=50, ge=0, le=200)

    @field_validator("max_catches", mode="before")
    @classmethod
    def _no_bool_max_catches(cls, value: Any) -> Any:
        return _reject_bool_int(value, field_name="max_catches")


class NLQAskRequest(BaseModel):
    """Request payload for ``POST /api/nlq/ask``."""

    question: str
    primary_unit: WeightUnit = "lb"
    max_catches: int = Field(default=50, ge=0, le=200)

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        return _clean_required_text(value, field_name="question")

    @field_validator("max_catches", mode="before")
    @classmethod
    def _no_bool_max_catches(cls, value: Any) -> Any:
        return _reject_bool_int(value, field_name="max_catches")


class NLQResponseDTO(BaseModel):
    """Pure JSON NLQ response (zero Plotly figures) for ``/api/nlq/ask`` & ``/api/nlq/presets/{id}``."""

    question: str
    source: Literal["ai", "preset"]
    is_supported: bool
    answer: str
    filter_pills: list[str] = Field(default_factory=list)
    headline_stats: dict[str, Any] | None = None
    chart_kind: str | None = None
    chart_data: dict[str, Any] | None = None
    matched_catches: list[CatchDTO] = Field(default_factory=list)
    total_matched: int = 0
    effort_safe: bool = False
    from_cache: bool = False
    demo_remaining: int | None = None
    error: str | None = None
    error_code: str | None = None
