"""FastAPI router for Headless Analytics, Compare A vs B, Presets & Gemini NLQ."""

from __future__ import annotations

import time
from datetime import UTC

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse

from src.api.dependencies import (
    RequestContext,
    get_request_context,
    should_record_demo_telemetry,
)
from src.api.schemas.analytics import (
    AnalyticsSnapshotDTO,
    ComparisonResponseDTO,
    NLQAskRequest,
    NLQPresetDTO,
    NLQPresetRunRequest,
    NLQPresetsResponseDTO,
    NLQResponseDTO,
)
from src.api.schemas.fishing import CatchDTO
from src.services.analytics_service import (
    ALL_LAKES_OPTION,
    DEMO_NLQ_MAX_QUESTIONS,
    ComparisonMode,
    build_comparison_summary,
    build_nlq_scope_id,
    get_demo_nlq_remaining,
    load_analytics_snapshot,
    submit_nlq_question,
)
from src.telemetry.store import NLQOutcome
from src.utils.analytics import UK_TIMEZONE
from src.utils.nlq import lookup_cached_translation
from src.utils.nlq_engine import NLQ_PRESETS, NLQExecutionResult, run_nlq_preset

router = APIRouter(prefix="/api", tags=["analytics", "nlq"])

_NLQ_ERROR_STATUS_MAP: dict[str, int] = {
    "demo_limit_reached": status.HTTP_429_TOO_MANY_REQUESTS,
    "rate_limited": status.HTTP_429_TOO_MANY_REQUESTS,
    "not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
    "timeout": status.HTTP_503_SERVICE_UNAVAILABLE,
    "api_error": status.HTTP_503_SERVICE_UNAVAILABLE,
    "invalid_response": status.HTTP_503_SERVICE_UNAVAILABLE,
}


def _clean_lake_scope(lake_name: str | None) -> str | None:
    if lake_name is None:
        return None
    cleaned = lake_name.strip()
    if not cleaned or cleaned.casefold() == ALL_LAKES_OPTION.casefold():
        return None
    return cleaned


def _resolve_today_uk(ctx: RequestContext) -> str | None:
    if ctx.now is None:
        return None
    current = ctx.now if ctx.now.tzinfo is not None else ctx.now.replace(tzinfo=UTC)
    return current.astimezone(UK_TIMEZONE).strftime("%Y-%m-%d")


def _copy_set_cookie_headers(source: Response, target: Response) -> None:
    """Preserve any Set-Cookie headers (e.g. refreshed Demo cookie) on custom JSONResponse returns."""
    for name, value in source.raw_headers:
        if name.lower() == b"set-cookie":
            target.raw_headers.append((name, value))


def _serialize_nlq_result(
    result: NLQExecutionResult,
    *,
    demo_remaining: int | None,
    max_catches: int,
) -> NLQResponseDTO:
    capped_catches = result.matched_catches[:max_catches] if max_catches > 0 else ()
    return NLQResponseDTO(
        question=result.question,
        source=result.source,
        is_supported=bool(result.is_supported),
        answer=result.answer,
        filter_pills=list(result.filter_pills),
        headline_stats=result.headline_stats,
        chart_kind=result.chart_kind,
        chart_data=result.chart_data,
        matched_catches=[CatchDTO.from_row(row) for row in capped_catches],
        total_matched=int(result.total_matched),
        effort_safe=bool(result.effort_safe),
        from_cache=bool(result.from_cache),
        demo_remaining=demo_remaining,
        error=result.error,
        error_code=result.error_code,
    )


@router.get("/analytics/snapshot", response_model=AnalyticsSnapshotDTO)
def get_analytics_snapshot(
    lake_name: str | None = None,
    ctx: RequestContext = Depends(get_request_context),
) -> AnalyticsSnapshotDTO:
    """Return the complete JSON AnalyticsSnapshot (3 bulk queries, canonical integer grams)."""
    scope = _clean_lake_scope(lake_name)
    snapshot = load_analytics_snapshot(lake_name=scope, db_path=ctx.active_db_path)
    return AnalyticsSnapshotDTO.from_snapshot(snapshot)


@router.get("/analytics/compare", response_model=ComparisonResponseDTO)
def get_analytics_compare(
    mode: ComparisonMode = Query(...),
    value_a: str = Query(..., min_length=1),
    value_b: str = Query(..., min_length=1),
    lake_name: str | None = None,
    ctx: RequestContext = Depends(get_request_context),
) -> ComparisonResponseDTO:
    """Compare two lakes, swims, baits, UK seasons, or moon phases side by side (effort-safe)."""
    scope = _clean_lake_scope(lake_name)
    summary = build_comparison_summary(
        mode,
        value_a,
        value_b,
        db_path=ctx.active_db_path,
        lake_name=scope,
    )
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            "compare_run",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            meta={"mode": str(mode)},
            now=ctx.now,
        )
    return ComparisonResponseDTO.from_summary(summary)


@router.get("/nlq/presets", response_model=NLQPresetsResponseDTO)
def list_nlq_presets(
    ctx: RequestContext = Depends(get_request_context),
) -> NLQPresetsResponseDTO:
    """Return metadata for the 5 offline-capable instant presets and current Demo AI quota."""
    presets = [
        NLQPresetDTO(
            id=preset.id,
            label=preset.label,
            aggregation_intent=preset.spec.aggregation_intent,
            recommended_chart=preset.spec.recommended_chart,
        )
        for preset in NLQ_PRESETS
    ]
    return NLQPresetsResponseDTO(
        presets=presets,
        demo_nlq_remaining=get_demo_nlq_remaining(
            ctx.visitor_state,
            is_demo_mode=ctx.is_demo_mode,
        ),
        demo_nlq_max_questions=DEMO_NLQ_MAX_QUESTIONS,
    )


@router.post("/nlq/presets/{preset_id}", response_model=NLQResponseDTO)
def execute_nlq_preset(
    preset_id: str,
    payload: NLQPresetRunRequest | None = None,
    ctx: RequestContext = Depends(get_request_context),
) -> NLQResponseDTO:
    """Run one of the 5 zero-API-call presets with include_figure=False (never uses Demo quota)."""
    opts = payload if payload is not None else NLQPresetRunRequest()
    result = run_nlq_preset(
        preset_id,
        db_path=ctx.active_db_path,
        primary_unit=opts.primary_unit,
    )
    if should_record_demo_telemetry(ctx):
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        ctx.telemetry_store.record_feature_action(
            ctx.demo_session_id,
            f"nlq_preset:{preset_id}",
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            is_nlq_preset=True,
            now=ctx.now,
        )
    remaining = get_demo_nlq_remaining(
        ctx.visitor_state,
        is_demo_mode=ctx.is_demo_mode,
    )
    return _serialize_nlq_result(
        result,
        demo_remaining=remaining,
        max_catches=opts.max_catches,
    )


@router.post(
    "/nlq/ask",
    response_model=NLQResponseDTO,
    responses={
        429: {"model": NLQResponseDTO},
        503: {"model": NLQResponseDTO},
    },
)
def ask_nlq_question(
    payload: NLQAskRequest,
    response: Response,
    ctx: RequestContext = Depends(get_request_context),
) -> NLQResponseDTO | JSONResponse:
    """Translate and deterministically execute a natural-language angling query (zero Plotly)."""
    today_uk = _resolve_today_uk(ctx)
    started_perf = time.perf_counter()
    if ctx.is_demo_mode:
        session_remaining = get_demo_nlq_remaining(
            ctx.visitor_state,
            is_demo_mode=True,
        )
        cleaned_question = payload.question.strip()
        if (
            session_remaining is not None
            and session_remaining > 0
            and cleaned_question
            and ctx.nlq_config is not None
        ):
            scope_id = build_nlq_scope_id(ctx.active_db_path, is_demo_mode=True)
            cached = lookup_cached_translation(
                cleaned_question,
                scope_id,
                config=ctx.nlq_config,
                today_uk=today_uk,
            )
            if cached is None:
                allowed, retry_after, limit_scope = ctx.session_store.check_demo_nlq_budget(
                    ctx.client_ip,
                    now=ctx.now,
                )
                if not allowed:
                    scope_msg = (
                        "Hourly Demo AI limit reached for this IP."
                        if limit_scope == "ip"
                        else "Service-wide hourly Demo AI limit reached."
                    )
                    limit_msg = (
                        f"{scope_msg} Try again in {retry_after}s — "
                        "all 5 instant preset buttons remain unlimited!"
                    )
                    dto = NLQResponseDTO(
                        question=cleaned_question,
                        source="ai",
                        is_supported=False,
                        answer=limit_msg,
                        filter_pills=[],
                        headline_stats=None,
                        chart_kind=None,
                        chart_data=None,
                        matched_catches=[],
                        total_matched=0,
                        effort_safe=False,
                        from_cache=False,
                        demo_remaining=session_remaining,
                        error=limit_msg,
                        error_code="rate_limited",
                    )
                    err_response = JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content=dto.model_dump(),
                        headers={"Retry-After": str(max(1, retry_after))},
                    )
                    if should_record_demo_telemetry(ctx):
                        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
                        elapsed_ms = int((time.perf_counter() - started_perf) * 1000)
                        ctx.telemetry_store.record_nlq_query(
                            ctx.demo_session_id,
                            client_ip=ctx.client_ip,
                            user_agent=ctx.user_agent,
                            question=cleaned_question,
                            outcome="rate_limited",
                            from_cache=False,
                            latency_ms=elapsed_ms,
                            now=ctx.now,
                        )
                    _copy_set_cookie_headers(response, err_response)
                    return err_response

    result = submit_nlq_question(
        ctx.visitor_state,
        payload.question,
        db_path=ctx.active_db_path,
        primary_unit=payload.primary_unit,
        is_demo_mode=ctx.is_demo_mode,
        config=ctx.nlq_config,
        today_uk=today_uk,
        llm_caller=ctx.nlq_llm_caller,
    )
    if (
        ctx.is_demo_mode
        and not result.from_cache
        and result.error_code not in {"empty_question", "not_configured", "demo_limit_reached"}
    ):
        ctx.session_store.record_demo_nlq_call(ctx.client_ip, now=ctx.now)

    remaining = get_demo_nlq_remaining(
        ctx.visitor_state,
        is_demo_mode=ctx.is_demo_mode,
    )
    dto = _serialize_nlq_result(
        result,
        demo_remaining=remaining,
        max_catches=payload.max_catches,
    )

    if should_record_demo_telemetry(ctx) and result.error_code != "empty_question":
        assert ctx.telemetry_store is not None and ctx.demo_session_id is not None
        elapsed_ms = int((time.perf_counter() - started_perf) * 1000)
        outcome: NLQOutcome
        if result.error_code == "demo_limit_reached":
            outcome = "demo_limit_reached"
        elif result.error_code == "rate_limited":
            outcome = "rate_limited"
        elif result.error_code is not None or result.error is not None:
            outcome = "error"
        elif result.from_cache:
            outcome = "cached_ok"
        elif not result.is_supported:
            outcome = "unsupported"
        else:
            outcome = "live_ok"
        ctx.telemetry_store.record_nlq_query(
            ctx.demo_session_id,
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
            question=payload.question,
            outcome=outcome,
            from_cache=bool(result.from_cache),
            latency_ms=elapsed_ms,
            now=ctx.now,
        )

    if result.error_code is not None or result.error is not None:
        http_status = _NLQ_ERROR_STATUS_MAP.get(
            result.error_code or "",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        err_response = JSONResponse(status_code=http_status, content=dto.model_dump())
        _copy_set_cookie_headers(response, err_response)
        return err_response

    return dto
