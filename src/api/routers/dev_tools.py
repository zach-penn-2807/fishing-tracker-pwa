"""FastAPI router for Dev Tools controls and v2.0/v2.1 JSON Transfer endpoints."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from src.api.dependencies import (
    RequestContext,
    get_request_context,
    require_non_demo,
    require_sandbox_writable,
    set_env_mode_cookie,
    should_record_demo_telemetry,
)
from src.api.schemas.dev_tools import (
    AnomalyFlagDTO,
    BackfillReportDTO,
    DevToolsCapabilitiesDTO,
    DevToolsStatusDTO,
    EnvironmentSwitchRequest,
    EnvironmentSwitchResponseDTO,
    FlaggedCatchMatchDTO,
    ImportMode,
    ImportReportDTO,
    SandboxActionResponseDTO,
    TransferApplyAnomaliesRequest,
    TransferApplyAnomaliesResponseDTO,
    TransferImportRequest,
    TransferPreviewRequest,
    TransferPreviewResponseDTO,
)
from src.database.db import (
    clear_test_database,
    count_catches,
    count_sessions,
    get_catches_missing_environment,
    init_db,
)
from src.database.demo_sandbox import clear_demo_sandbox, reset_demo_sandbox
from src.database.env import (
    build_backup_filename,
    get_environment_label,
    is_database_empty,
)
from src.database.transfer_db import (
    export_v2_bundle_json,
    import_v2_bundle,
    preview_import_bundle,
)
from src.services.app_service import (
    can_mutate_sandbox_data,
    can_switch_environment,
    format_media_storage_status,
    format_storage_status,
)
from src.services.lake_service import can_run_weather_backfill, format_backfill_summary
from src.services.transfer_service import (
    apply_anomaly_edits,
    build_export_source,
    build_pre_import_backup_payload,
    can_execute_import,
    get_current_value_for_anomaly,
    is_import_allowed,
    should_prompt_pre_import_backup,
)
from src.utils.media import clear_local_test_media
from src.utils.nlq import clear_nlq_cache, describe_nlq_status
from src.utils.seeder import seed_test_database
from src.utils.transfer import parse_iso_timestamp
from src.utils.weather import backfill_missing_environment, clear_weather_cache

router = APIRouter(prefix="/api", tags=["dev-tools", "transfer"])


def _copy_set_cookie_headers(source: Response, target: Response) -> None:
    """Preserve any Set-Cookie headers (e.g. refreshed Demo cookie) on custom Response returns."""
    for name, value in source.raw_headers:
        if name.lower() == b"set-cookie":
            target.raw_headers.append((name, value))


def _normalize_export_bound(raw: str | None, *, is_end: bool) -> str | None:
    """Validate an export date/datetime bound, expanding YYYY-MM-DD to full day boundaries."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    if len(cleaned) == 10:
        try:
            parsed_date = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid ISO date bound: {raw!r}") from exc
        bound_time = datetime.max.time() if is_end else datetime.min.time()
        return datetime.combine(parsed_date, bound_time).isoformat()

    if parse_iso_timestamp(cleaned) is None:
        raise ValueError(f"Invalid ISO-8601 datetime bound: {raw!r}")
    return cleaned


def _build_dev_tools_status(
    ctx: RequestContext,
    *,
    is_test_mode: bool | None = None,
    db_path: Path | None = None,
) -> DevToolsStatusDTO:
    """Assemble secret-free status labels, counts, and capability flags for Dev Tools."""
    target_is_test = ctx.is_test_mode if is_test_mode is None else is_test_mode
    target_db = ctx.active_db_path if db_path is None else db_path

    storage_label = format_storage_status(
        target_db,
        live_db_path=ctx.live_db_path,
        is_demo_mode=ctx.is_demo_mode,
    )
    media_label = format_media_storage_status(
        target_db,
        live_db_path=ctx.live_db_path,
        demo_dir=ctx.demo_dir,
        local_media_dir=ctx.local_media_dir,
        is_demo_mode=ctx.is_demo_mode,
    )
    nlq_label = describe_nlq_status(
        is_demo_mode=ctx.is_demo_mode,
        config=ctx.nlq_config,
    )

    session_count = count_sessions(db_path=target_db)
    catch_count = count_catches(db_path=target_db)
    empty = is_database_empty(target_db, live_db_path=ctx.live_db_path)
    missing_weather = len(get_catches_missing_environment(db_path=target_db))

    return DevToolsStatusDTO(
        public_demo_enabled=ctx.public_demo_enabled,
        is_demo_mode=ctx.is_demo_mode,
        is_test_mode=target_is_test,
        environment_label=get_environment_label(
            target_is_test,
            is_demo_mode=ctx.is_demo_mode,
        ),
        storage_status=storage_label,
        media_status=media_label,
        nlq_status=nlq_label,
        session_count=int(session_count),
        catch_count=int(catch_count),
        is_empty=bool(empty),
        missing_weather_count=int(missing_weather),
        capabilities=DevToolsCapabilitiesDTO(
            can_switch_environment=can_switch_environment(ctx.is_demo_mode),
            can_mutate_sandbox=can_mutate_sandbox_data(
                target_is_test,
                ctx.is_demo_mode,
            ),
            can_run_weather_backfill=can_run_weather_backfill(ctx.is_demo_mode),
            can_import=is_import_allowed(ctx.is_demo_mode),
        ),
    )


def _build_preview_dto(
    payload: dict[str, Any],
    *,
    mode: ImportMode,
    ctx: RequestContext,
) -> TransferPreviewResponseDTO:
    """Validate a v2.0/v2.1 bundle and build the structured TransferPreviewResponseDTO."""
    preview = preview_import_bundle(
        payload,
        mode=mode,
        db_path=ctx.active_db_path,
    )
    prepared = preview.prepared
    needs_backup = should_prompt_pre_import_backup(
        ctx.active_db_path,
        live_db_path=ctx.live_db_path,
    )

    anomalies = [
        AnomalyFlagDTO(
            level=flag.level,
            entity_type=flag.entity_type,
            ref_id=flag.ref_id,
            field_name=flag.field_name,
            message=flag.message,
            current_value=get_current_value_for_anomaly(payload, flag),
        )
        for flag in prepared.anomalies
    ]
    flagged_matches = [
        FlaggedCatchMatchDTO.from_match(match) for match in preview.flagged_matches
    ]

    stint_count = sum(len(s.get("swim_stints", [])) for s in prepared.sessions)
    catch_count = sum(len(s.get("catches", [])) for s in prepared.sessions)

    return TransferPreviewResponseDTO(
        mode=mode,
        format_version=prepared.format_version,
        source=prepared.source,
        is_valid=len(prepared.errors) == 0,
        errors=list(prepared.errors),
        anomalies=anomalies,
        flagged_matches=flagged_matches,
        needs_backup_prompt=bool(needs_backup),
        session_count=len(prepared.sessions),
        stint_count=int(stint_count),
        catch_count=int(catch_count),
        lake_location_count=len(prepared.lake_locations),
        moon_backfilled_count=int(prepared.moon_backfilled_count),
    )


# --- Dev Tools Endpoints ---


@router.get("/dev-tools/status", response_model=DevToolsStatusDTO)
def get_dev_tools_status(
    ctx: RequestContext = Depends(get_request_context),
) -> DevToolsStatusDTO:
    """Return secret-free, Demo-masked Dev Tools status, counts, and capability flags."""
    return _build_dev_tools_status(ctx)


@router.post("/dev-tools/environment", response_model=EnvironmentSwitchResponseDTO)
def post_dev_tools_environment(
    payload: EnvironmentSwitchRequest,
    response: Response,
    ctx: RequestContext = Depends(require_non_demo),
) -> EnvironmentSwitchResponseDTO:
    """Switch between Live and Test mode via HttpOnly cookie and flush process caches."""
    set_env_mode_cookie(response, payload.mode, secure=ctx.is_https)

    target_is_test = payload.mode == "test"
    target_db_path = ctx.test_db_path if target_is_test else ctx.live_db_path
    init_db(target_db_path)

    clear_nlq_cache()
    clear_weather_cache()

    env_label = get_environment_label(target_is_test, is_demo_mode=False)
    status_dto = _build_dev_tools_status(
        ctx,
        is_test_mode=target_is_test,
        db_path=target_db_path,
    )
    return EnvironmentSwitchResponseDTO(
        mode=payload.mode,
        message=f"Switched active environment to {env_label} Mode.",
        status=status_dto,
    )


@router.post("/dev-tools/sandbox/seed", response_model=SandboxActionResponseDTO)
def post_dev_tools_sandbox_seed(
    ctx: RequestContext = Depends(require_sandbox_writable),
) -> SandboxActionResponseDTO:
    """Replace Test or Demo sandbox rows with freshly randomised sessions (blocked in Live)."""
    if ctx.is_demo_mode:
        report = reset_demo_sandbox(
            db_path=ctx.active_db_path,
            live_db_path=ctx.live_db_path,
            session_count=ctx.demo_session_count,
            rng_seed=ctx.demo_rng_seed,
            now=ctx.now,
        )
        if should_record_demo_telemetry(ctx):
            assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
            ctx.telemetry_store.record_feature_action(
                ctx.demo_session_id,
                "demo_reset",
                client_ip=ctx.client_ip,
                user_agent=ctx.user_agent,
                now=ctx.now,
            )
        message = (
            f"Seeded Demo sandbox with {report.sessions_inserted} randomised sessions "
            f"and {report.catches_inserted} catches."
        )
    else:
        report = seed_test_database(
            db_path=ctx.active_db_path,
            live_db_path=ctx.live_db_path,
            session_count=ctx.demo_session_count,
            rng_seed=ctx.demo_rng_seed,
        )
        clear_local_test_media(local_media_dir=ctx.local_media_dir)
        clear_nlq_cache()
        clear_weather_cache()
        message = (
            f"Seeded Test database with {report.sessions_inserted} randomised sessions "
            f"and {report.catches_inserted} catches."
        )

    return SandboxActionResponseDTO(
        action="seed",
        message=message,
        sessions_inserted=int(report.sessions_inserted),
        catches_inserted=int(report.catches_inserted),
        status=_build_dev_tools_status(ctx),
    )


@router.post("/dev-tools/sandbox/clear", response_model=SandboxActionResponseDTO)
def post_dev_tools_sandbox_clear(
    ctx: RequestContext = Depends(require_sandbox_writable),
) -> SandboxActionResponseDTO:
    """Clear all rows and local photos from Test or Demo sandbox (blocked in Live)."""
    if ctx.is_demo_mode:
        clear_demo_sandbox(
            db_path=ctx.active_db_path,
            live_db_path=ctx.live_db_path,
            now=ctx.now,
        )
        if should_record_demo_telemetry(ctx):
            assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
            ctx.telemetry_store.record_feature_action(
                ctx.demo_session_id,
                "demo_cleared",
                client_ip=ctx.client_ip,
                user_agent=ctx.user_agent,
                now=ctx.now,
            )
        message = "Demo sandbox cleared."
    else:
        clear_test_database(
            db_path=ctx.active_db_path,
            live_db_path=ctx.live_db_path,
        )
        clear_local_test_media(local_media_dir=ctx.local_media_dir)
        clear_nlq_cache()
        clear_weather_cache()
        message = "Test database cleared."

    return SandboxActionResponseDTO(
        action="clear",
        message=message,
        sessions_inserted=0,
        catches_inserted=0,
        status=_build_dev_tools_status(ctx),
    )


@router.post("/dev-tools/weather/backfill", response_model=BackfillReportDTO)
def post_dev_tools_weather_backfill(
    ctx: RequestContext = Depends(require_non_demo),
) -> BackfillReportDTO:
    """Run batched Open-Meteo weather and offline lunar backfill for missing catches."""
    report = backfill_missing_environment(
        db_path=ctx.active_db_path,
        now=ctx.now,
        opener=ctx.weather_opener,
    )
    return BackfillReportDTO.from_report(
        report,
        summary=format_backfill_summary(report),
    )


# --- JSON Transfer Endpoints ---


@router.get("/transfer/export")
def get_transfer_export(
    response: Response,
    lake_name: str | None = None,
    from_dt: str | None = None,
    to_dt: str | None = None,
    session_ids: list[int] | None = Query(default=None),
    backup: bool = False,
    ctx: RequestContext = Depends(get_request_context),
) -> Response:
    """Download a v2.1 JSON backup (full unfiltered when backup=true, filtered otherwise)."""
    if backup:
        json_text, filename, _ = build_pre_import_backup_payload(
            db_path=ctx.active_db_path,
            is_test_mode=ctx.is_test_mode,
            now=ctx.now,
            is_demo_mode=ctx.is_demo_mode,
        )
    else:
        clean_lake = (
            lake_name.strip()
            if lake_name and lake_name.strip() and lake_name.strip().casefold() != "all"
            else None
        )
        from_iso = _normalize_export_bound(from_dt, is_end=False)
        to_iso = _normalize_export_bound(to_dt, is_end=True)

        json_text = export_v2_bundle_json(
            lake_name=clean_lake,
            from_dt=from_iso,
            to_dt=to_iso,
            session_ids=session_ids or None,
            source=build_export_source(ctx.is_test_mode, is_demo_mode=ctx.is_demo_mode),
            db_path=ctx.active_db_path,
        )
        filename = build_backup_filename(
            is_test_mode=ctx.is_test_mode,
            now=ctx.now,
            is_demo_mode=ctx.is_demo_mode,
        )

    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "json_exported",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            now=ctx.now,
        )

    download_response = Response(
        content=json_text,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
    _copy_set_cookie_headers(response, download_response)
    return download_response


@router.post("/transfer/preview", response_model=TransferPreviewResponseDTO)
def post_transfer_preview(
    payload: TransferPreviewRequest,
    ctx: RequestContext = Depends(require_non_demo),
) -> TransferPreviewResponseDTO:
    """Validate a v2.0/v2.1 JSON bundle, flag anomalies with current_value, and detect duplicates."""
    return _build_preview_dto(payload.payload, mode=payload.mode, ctx=ctx)


@router.post("/transfer/apply-anomalies", response_model=TransferApplyAnomaliesResponseDTO)
def post_transfer_apply_anomalies(
    payload: TransferApplyAnomaliesRequest,
    ctx: RequestContext = Depends(require_non_demo),
) -> TransferApplyAnomaliesResponseDTO:
    """Apply inline anomaly edits to a working bundle and return the updated bundle + preview."""
    edits_map: dict[tuple[str, str, str], str] = {
        (edit.entity_type, edit.ref_id, edit.field_name): edit.value
        for edit in payload.edits
    }
    updated_payload = apply_anomaly_edits(payload.payload, edits_map)
    preview_dto = _build_preview_dto(updated_payload, mode=payload.mode, ctx=ctx)
    return TransferApplyAnomaliesResponseDTO(
        payload=updated_payload,
        preview=preview_dto,
    )


@router.post("/transfer/import", response_model=ImportReportDTO)
def post_transfer_import(
    payload: TransferImportRequest,
    ctx: RequestContext = Depends(require_non_demo),
) -> ImportReportDTO:
    """Enforce pre-import backup/replace safety gates and execute an atomic v2.0/v2.1 import."""
    needs_backup = should_prompt_pre_import_backup(
        ctx.active_db_path,
        live_db_path=ctx.live_db_path,
    )
    allowed = can_execute_import(
        mode=payload.mode,
        confirm_replace=payload.confirm_replace,
        needs_backup_prompt=needs_backup,
        backup_downloaded=payload.backup_acknowledged,
        skip_backup=False,
        is_demo_mode=ctx.is_demo_mode,
    )
    if not allowed:
        if payload.mode == "replace" and not payload.confirm_replace:
            raise ValueError("Replace All mode requires confirm_replace=true.")
        raise ValueError(
            "Target database is not empty; confirm backup_acknowledged=true before importing."
        )

    report = import_v2_bundle(
        payload.payload,
        mode=payload.mode,
        deflagged_catch_refs=set(payload.deflagged_catch_refs),
        db_path=ctx.active_db_path,
    )
    clear_nlq_cache()

    env_label = get_environment_label(ctx.is_test_mode, is_demo_mode=ctx.is_demo_mode)
    return ImportReportDTO.from_report(report, environment_label=env_label)
