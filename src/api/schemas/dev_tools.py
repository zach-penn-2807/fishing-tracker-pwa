"""Strict Pydantic v2 DTOs for Offline Sync Bridge, Dev Tools, and JSON Transfer routers."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from src.database.transfer_db import FlaggedCatchMatch, ImportReport
from src.utils.offline_sync import (
    FailedEventSummary,
    OfflineSyncReport,
    SyncedEventSummary,
)
from src.utils.weather import BackfillReport

WeightUnit = Literal["lb", "kg"]
EnvMode = Literal["live", "test"]
ImportMode = Literal["append", "replace"]
AnomalyEntityType = Literal["session", "stint", "catch"]

MAX_OFFLINE_SYNC_EVENTS = 500


def _clean_required_text(value: str, *, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty.")
    return cleaned


# --- Offline Sync Bridge DTOs ---


class OfflineActiveSessionDTO(BaseModel):
    """Minimal active session context cached client-side for bankside offline logging."""

    session_id: int
    lake_name: str
    swim_name: str
    start_time: str


class OfflineContextSnapshotDTO(BaseModel):
    """Read-only snapshot of active session and tackle options for offline PWA caching."""

    active_session: OfflineActiveSessionDTO | None = None
    known_lakes: list[str]
    known_swims_by_lake: dict[str, list[str]]
    all_swims: list[str]
    known_baits: list[str]
    known_rigs: list[str]
    primary_unit: WeightUnit
    updated_at: str

    @classmethod
    def from_snapshot(cls, snapshot: dict[str, Any]) -> OfflineContextSnapshotDTO:
        raw_active = snapshot.get("active_session")
        active_dto = (
            OfflineActiveSessionDTO(
                session_id=int(raw_active["session_id"]),
                lake_name=str(raw_active["lake_name"]),
                swim_name=str(raw_active.get("swim_name") or ""),
                start_time=str(raw_active["start_time"]),
            )
            if isinstance(raw_active, dict)
            else None
        )
        return cls(
            active_session=active_dto,
            known_lakes=[str(item) for item in snapshot.get("known_lakes", [])],
            known_swims_by_lake={
                str(lake): [str(swim) for swim in swims]
                for lake, swims in dict(snapshot.get("known_swims_by_lake", {})).items()
            },
            all_swims=[str(item) for item in snapshot.get("all_swims", [])],
            known_baits=[str(item) for item in snapshot.get("known_baits", [])],
            known_rigs=[str(item) for item in snapshot.get("known_rigs", [])],
            primary_unit="kg" if snapshot.get("primary_unit") == "kg" else "lb",
            updated_at=str(snapshot.get("updated_at") or ""),
        )


class OfflineContextResponseDTO(BaseModel):
    """Wrapper returned by ``GET /api/offline/context`` (zero-DB ``enabled=False`` in Demo)."""

    enabled: bool
    context: OfflineContextSnapshotDTO | None = None


class OfflineSyncRequest(BaseModel):
    """Batch of raw bankside offline events to replay chronologically.

    Individual items are kept as ``Any`` so ``sync_offline_queue()`` can isolate malformed
    entries into ``failed[]`` without discarding valid catches in the same batch.
    """

    events: list[Any] = Field(default_factory=list, max_length=MAX_OFFLINE_SYNC_EVENTS)


class OfflineSyncedEventDTO(BaseModel):
    """Structured summary of an offline event that synced cleanly or matched a duplicate."""

    event_id: str
    event_type: str
    label: str
    timestamp: str
    weather_enriched: bool = False
    carp_type: str | None = None
    weight_grams: int | None = None
    rod: str | None = None

    @classmethod
    def from_summary(cls, summary: SyncedEventSummary) -> OfflineSyncedEventDTO:
        return cls(
            event_id=summary.event_id,
            event_type=summary.event_type,
            label=summary.label,
            timestamp=summary.timestamp,
            weather_enriched=bool(summary.weather_enriched),
            carp_type=summary.carp_type,
            weight_grams=summary.weight_grams,
            rod=summary.rod,
        )


class OfflineFailedEventDTO(BaseModel):
    """Structured summary of an offline event that failed and remains queued for retry."""

    event_id: str
    event_type: str
    label: str
    reason: str
    carp_type: str | None = None
    weight_grams: int | None = None
    rod: str | None = None

    @classmethod
    def from_summary(cls, summary: FailedEventSummary) -> OfflineFailedEventDTO:
        return cls(
            event_id=summary.event_id,
            event_type=summary.event_type,
            label=summary.label,
            reason=summary.reason,
            carp_type=summary.carp_type,
            weight_grams=summary.weight_grams,
            rod=summary.rod,
        )


class OfflineSyncResponseDTO(BaseModel):
    """Chronological replay outcome returned by ``POST /api/offline/sync``."""

    total_received: int
    synced: list[OfflineSyncedEventDTO]
    duplicates: list[OfflineSyncedEventDTO]
    failed: list[OfflineFailedEventDTO]
    clearable_event_ids: list[str]
    synced_count: int
    duplicate_count: int
    failed_count: int
    has_activity: bool

    @classmethod
    def from_report(cls, report: OfflineSyncReport) -> OfflineSyncResponseDTO:
        return cls(
            total_received=int(report.total_received),
            synced=[OfflineSyncedEventDTO.from_summary(item) for item in report.synced],
            duplicates=[
                OfflineSyncedEventDTO.from_summary(item)
                for item in report.skipped_duplicates
            ],
            failed=[OfflineFailedEventDTO.from_summary(item) for item in report.failed],
            clearable_event_ids=list(report.clearable_event_ids),
            synced_count=int(report.synced_count),
            duplicate_count=int(report.duplicate_count),
            failed_count=int(report.failed_count),
            has_activity=bool(report.has_activity),
        )


# --- Dev Tools DTOs ---


class DevToolsCapabilitiesDTO(BaseModel):
    """Server-enforced mode permissions driving Dev Tools UI controls."""

    can_switch_environment: bool
    can_mutate_sandbox: bool
    can_run_weather_backfill: bool
    can_import: bool


class DevToolsStatusDTO(BaseModel):
    """Secret-free environment, storage, media, NLQ, and DB counts summary."""

    public_demo_enabled: bool
    is_demo_mode: bool
    is_test_mode: bool
    environment_label: str
    storage_status: str
    media_status: str
    nlq_status: str
    session_count: int
    catch_count: int
    is_empty: bool
    missing_weather_count: int
    capabilities: DevToolsCapabilitiesDTO


class EnvironmentSwitchRequest(BaseModel):
    """Requested target environment for ``POST /api/dev-tools/environment``."""

    mode: EnvMode


class EnvironmentSwitchResponseDTO(BaseModel):
    """Outcome of switching between Live and Test mode."""

    mode: EnvMode
    message: str
    status: DevToolsStatusDTO


class SandboxActionResponseDTO(BaseModel):
    """Outcome of seeding or clearing the Test or Demo sandbox."""

    action: Literal["seed", "clear"]
    message: str
    sessions_inserted: int = 0
    catches_inserted: int = 0
    status: DevToolsStatusDTO


class BackfillReportDTO(BaseModel):
    """Structured result of a batched weather and lunar backfill run."""

    total_candidates: int
    weather_updated: int
    moon_updated: int
    failed_weather: int
    skipped_no_location: int
    unconfigured_lakes: list[str]
    api_calls: int
    summary: str

    @classmethod
    def from_report(cls, report: BackfillReport, *, summary: str) -> BackfillReportDTO:
        return cls(
            total_candidates=int(report.total_candidates),
            weather_updated=int(report.weather_updated),
            moon_updated=int(report.moon_updated),
            failed_weather=int(report.failed_weather),
            skipped_no_location=int(report.skipped_no_location),
            unconfigured_lakes=list(report.unconfigured_lakes),
            api_calls=int(report.api_calls),
            summary=summary,
        )


# --- JSON Transfer DTOs ---


class AnomalyFlagDTO(BaseModel):
    """Pre-import anomaly warning with pre-populated ``current_value`` for inline editing."""

    level: str
    entity_type: str
    ref_id: str
    field_name: str
    message: str
    current_value: str


class AnomalyEditDTO(BaseModel):
    """Single inline anomaly edit targeting a session, swim stint, or catch field."""

    entity_type: AnomalyEntityType
    ref_id: str = Field(..., min_length=1)
    field_name: str = Field(..., min_length=1)
    value: str

    @field_validator("ref_id")
    @classmethod
    def _validate_ref_id(cls, value: str) -> str:
        return _clean_required_text(value, field_name="ref_id")

    @field_validator("field_name")
    @classmethod
    def _validate_field_name(cls, value: str) -> str:
        return _clean_required_text(value, field_name="field_name")


class FlaggedCatchMatchDTO(BaseModel):
    """Catch matching the 4-field duplicate key ``(caught_at, weight_grams, carp_type, rod)``."""

    catch_ref: str
    temp_session_id: str
    temp_stint_id: str
    match_key: tuple[str, int, str, str]
    reason: str
    caught_at: str
    carp_type: str
    weight_grams: int
    rod: str
    lake_name: str
    swim_name: str

    @classmethod
    def from_match(cls, match: FlaggedCatchMatch) -> FlaggedCatchMatchDTO:
        catch = match.catch
        return cls(
            catch_ref=match.catch_ref,
            temp_session_id=match.temp_session_id,
            temp_stint_id=match.temp_stint_id,
            match_key=match.match_key,
            reason=match.reason,
            caught_at=str(catch.get("caught_at") or ""),
            carp_type=str(catch.get("carp_type") or ""),
            weight_grams=int(catch.get("weight_grams") or 0),
            rod=str(catch.get("rod") or ""),
            lake_name=str(catch.get("lake_name") or ""),
            swim_name=str(catch.get("swim_name") or ""),
        )


class TransferPreviewRequest(BaseModel):
    """Request body for ``POST /api/transfer/preview``."""

    payload: dict[str, Any]
    mode: ImportMode = "append"


class TransferPreviewResponseDTO(BaseModel):
    """Structured validation, anomaly, duplicate, and backup-gate preview for a v2.0/v2.1 bundle."""

    mode: ImportMode
    format_version: str
    source: str
    is_valid: bool
    errors: list[str]
    anomalies: list[AnomalyFlagDTO]
    flagged_matches: list[FlaggedCatchMatchDTO]
    needs_backup_prompt: bool
    session_count: int
    stint_count: int
    catch_count: int
    lake_location_count: int
    moon_backfilled_count: int


class TransferApplyAnomaliesRequest(BaseModel):
    """Request body for ``POST /api/transfer/apply-anomalies``."""

    payload: dict[str, Any]
    edits: list[AnomalyEditDTO] = Field(default_factory=list)
    mode: ImportMode = "append"


class TransferApplyAnomaliesResponseDTO(BaseModel):
    """Updated working JSON bundle paired with its fresh validation/anomaly preview."""

    payload: dict[str, Any]
    preview: TransferPreviewResponseDTO


class TransferImportRequest(BaseModel):
    """Request body for ``POST /api/transfer/import``."""

    payload: dict[str, Any]
    mode: ImportMode = "append"
    deflagged_catch_refs: list[str] = Field(default_factory=list)
    confirm_replace: bool = False
    backup_acknowledged: bool = False


class ImportReportDTO(BaseModel):
    """Atomic import execution outcome returned by ``POST /api/transfer/import``."""

    mode: str
    environment_label: str
    sessions_inserted: int
    sessions_reused: int
    stints_inserted: int
    stints_reused: int
    catches_inserted: int
    catches_skipped: int
    deflagged_imported: int
    moon_backfilled_count: int
    lake_locations_upserted: int

    @classmethod
    def from_report(
        cls,
        report: ImportReport,
        *,
        environment_label: str,
    ) -> ImportReportDTO:
        return cls(
            mode=report.mode,
            environment_label=environment_label,
            sessions_inserted=int(report.sessions_inserted),
            sessions_reused=int(report.sessions_reused),
            stints_inserted=int(report.stints_inserted),
            stints_reused=int(report.stints_reused),
            catches_inserted=int(report.catches_inserted),
            catches_skipped=int(report.catches_skipped),
            deflagged_imported=int(report.deflagged_imported),
            moon_backfilled_count=int(report.moon_backfilled_count),
            lake_locations_upserted=int(report.lake_locations_upserted),
        )
