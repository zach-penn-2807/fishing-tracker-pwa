"""Pure headless Explore analytics, Compare A vs B, and NLQ state orchestration service.

Zero Streamlit, Plotly, or src.ui imports — shared by the Streamlit compatibility UI and future FastAPI routers.
"""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from src.database.db import (
    get_all_sessions,
    get_all_swim_stints,
    normalize_season_name,
    query_catches,
    summarize_catches,
    uk_meteorological_season,
)
from src.utils.analytics import (
    AnalyticsSnapshot,
    EffortSummary,
    build_analytics_snapshot,
    compute_effort_summary,
    duration_hours,
)
from src.utils.formatting import (
    format_carp_ratio,
    format_weight,
)
from src.utils.moon import MOON_PHASES
from src.utils.nlq import GeminiConfig, NLQQuerySpec, lookup_cached_translation
from src.utils.nlq_engine import (
    NLQExecutionResult,
    ask_logbook,
    execute_nlq_spec,
    run_nlq_preset,
)

ALL_LAKES_OPTION = "All Lakes"
DEMO_NLQ_MAX_QUESTIONS = 3

NLQ_ACTIVE_PAYLOAD_KEY = "nlq_active_payload"
NLQ_QUESTION_INPUT_KEY = "nlq_question_input"
DEMO_NLQ_USED_COUNT_KEY = "demo_nlq_questions_used"

NLQ_TRANSIENT_STATE_KEYS: tuple[str, ...] = (
    NLQ_ACTIVE_PAYLOAD_KEY,
    NLQ_QUESTION_INPUT_KEY,
)

ComparisonMode = Literal["lake", "swim", "bait", "season", "moon"]
VALID_COMPARISON_MODES: frozenset[str] = frozenset({"lake", "swim", "bait", "season", "moon"})
_CANONICAL_MOON_PHASES: dict[str, str] = {phase.casefold(): phase for phase in MOON_PHASES}


def _normalize_moon_phase_value(value: str) -> str:
    """Resolve a moon phase label case-insensitively against the 8 canonical phases."""
    canonical = _CANONICAL_MOON_PHASES.get(value.casefold())
    if canonical is None:
        valid_list = ", ".join(MOON_PHASES)
        raise ValueError(f"Unsupported moon phase {value!r}; expected one of: {valid_list}.")
    return canonical


@dataclass(frozen=True)
class ComparisonSide:
    """Canonical integer-gram summary metrics for one side of a Compare A vs B view."""

    label: str
    value: str
    total: int
    mirrors: int
    commons: int
    max_grams: int
    avg_grams: int
    rods: dict[str, dict[str, int]]
    effort_safe: bool = False
    closed_sessions: int | None = None
    blank_rate_pct: float | None = None
    hours_fished: float | None = None
    hours_per_fish: float | None = None


@dataclass(frozen=True)
class ComparisonSummary:
    """Structured A vs B comparison payload shared by Explore UI and Phase 9 FastAPI."""

    mode: ComparisonMode
    lake_scope: str | None
    side_a: ComparisonSide
    side_b: ComparisonSide


def build_analytics_lake_options(lakes: list[str]) -> list[str]:
    """Build the top-level Explore scope selector options."""
    return [ALL_LAKES_OPTION, *lakes]


def resolve_selected_lake_scope(selected_option: str | None) -> str | None:
    """Convert the scope selector label into a lake_name filter (None for All Lakes)."""
    if not selected_option or selected_option == ALL_LAKES_OPTION:
        return None
    return selected_option


def load_analytics_snapshot(
    lake_name: str | None = None,
    db_path: Path | str | None = None,
) -> AnalyticsSnapshot:
    """Load sessions, stints, and catches in 3 bulk queries and build an AnalyticsSnapshot."""
    sessions = get_all_sessions(db_path=db_path)
    stints = get_all_swim_stints(lake_name=lake_name, db_path=db_path)
    catches = query_catches(lake_name=lake_name, db_path=db_path)
    return build_analytics_snapshot(sessions, stints, catches, lake_name=lake_name)


def format_effort_kpis(
    summary: EffortSummary,
    primary_unit: str = "lb",
) -> dict[str, str]:
    """Format an EffortSummary into ready-to-display metric labels."""
    pb_str = (
        format_weight(summary.personal_best_grams, primary_unit, show_secondary=False)
        if summary.personal_best_grams
        else "—"
    )
    avg_str = (
        format_weight(summary.average_weight_grams, primary_unit, show_secondary=False)
        if summary.average_weight_grams
        else "—"
    )
    hours_str = f"{summary.total_hours_fished:.1f}h" if summary.closed_sessions else "—"
    hpf_str = f"{summary.hours_per_fish:.1f}h" if summary.hours_per_fish is not None else "—"
    blank_str = f"{summary.blank_rate_pct:.1f}%" if summary.blank_rate_pct is not None else "—"

    open_note = ""
    if summary.open_sessions_excluded == 1:
        open_note = (
            "1 active session is excluded from closed effort stats "
            "(Hours Fished, Hours / Fish, and Blank Rate)."
        )
    elif summary.open_sessions_excluded > 1:
        open_note = (
            f"{summary.open_sessions_excluded} active sessions are excluded from closed effort stats "
            "(Hours Fished, Hours / Fish, and Blank Rate)."
        )

    return {
        "total_catches": str(summary.total_catches),
        "total_hours_fished": hours_str,
        "hours_per_fish": hpf_str,
        "blank_rate_pct": blank_str,
        "personal_best": pb_str,
        "average_weight": avg_str,
        "ratio": format_carp_ratio(summary.mirror_count, summary.common_count),
        "open_sessions_note": open_note,
    }


def _build_side_from_catches(
    *,
    label: str,
    value: str,
    catches: list[dict[str, Any]],
    effort_safe: bool = False,
    closed_sessions: int | None = None,
    blank_rate_pct: float | None = None,
    hours_fished: float | None = None,
    hours_per_fish: float | None = None,
) -> ComparisonSide:
    stats = summarize_catches(catches)
    return ComparisonSide(
        label=label,
        value=value,
        total=int(stats["total"]),
        mirrors=int(stats["mirrors"]),
        commons=int(stats["commons"]),
        max_grams=int(stats["max_grams"]),
        avg_grams=int(stats["avg_grams"]),
        rods=stats["rods"],
        effort_safe=effort_safe,
        closed_sessions=closed_sessions,
        blank_rate_pct=blank_rate_pct,
        hours_fished=hours_fished,
        hours_per_fish=hours_per_fish,
    )


def _compute_swim_side_effort(
    *,
    swim_value: str,
    scoped_stints: list[dict[str, Any]],
    closed_session_ids: set[int],
    side_catches: list[dict[str, Any]],
) -> tuple[float, float | None]:
    """Compute completed-stint hours_fished and hours_per_fish for a single swim (Option B)."""
    target_key = swim_value.casefold()
    closed_hours = 0.0
    closed_stint_ids: set[int] = set()

    for stint in scoped_stints:
        stint_swim = str(stint.get("swim_name") or "").strip()
        if stint_swim.casefold() != target_key:
            continue
        hours = duration_hours(stint.get("started_at"), stint.get("ended_at"))
        if hours is not None:
            closed_hours += hours
            if stint.get("id") is not None:
                closed_stint_ids.add(int(stint["id"]))

    closed_catch_count = 0
    for catch in side_catches:
        stint_id = catch.get("swim_stint_id")
        session_id = catch.get("session_id")
        in_closed_stint = (
            (stint_id is not None and int(stint_id) in closed_stint_ids)
            or (stint_id is None and session_id is not None and int(session_id) in closed_session_ids)
        )
        if in_closed_stint:
            closed_catch_count += 1

    rounded_hours = round(closed_hours, 2)
    hpf = (
        round(rounded_hours / closed_catch_count, 2)
        if rounded_hours > 0 and closed_catch_count > 0
        else None
    )
    return rounded_hours, hpf


def build_comparison_summary(
    mode: str,
    value_a: str,
    value_b: str,
    db_path: Path | str | None = None,
    *,
    lake_name: str | None = None,
) -> ComparisonSummary:
    """Compute canonical Compare A vs B summaries across lake, swim, bait, season, or moon.

    Computes Option B closed-interval effort stats only where mathematically valid:
    - ``lake`` & ``season``: full closed-session effort (closed_sessions, blank_rate_pct, hours_fished, hours_per_fish).
    - ``swim``: completed-stint hours_fished & hours_per_fish (blank_rate_pct & closed_sessions remain None).
    - ``bait`` & ``moon``: catch-only (effort_safe=False, all effort fields None — Effort Math Trap).

    Allows ``value_a == value_b`` so interactive dropdown switches never crash.
    """
    clean_mode = mode.strip().casefold()
    if clean_mode not in VALID_COMPARISON_MODES:
        valid_modes = ", ".join(sorted(VALID_COMPARISON_MODES))
        raise ValueError(f"Unsupported comparison mode {mode!r}; expected one of: {valid_modes}.")
    resolved_mode: ComparisonMode = clean_mode  # type: ignore[assignment]

    clean_a = value_a.strip()
    clean_b = value_b.strip()
    if not clean_a or not clean_b:
        raise ValueError("Both comparison values (value_a and value_b) must be non-empty.")

    if resolved_mode == "moon":
        clean_a = _normalize_moon_phase_value(clean_a)
        clean_b = _normalize_moon_phase_value(clean_b)
    elif resolved_mode == "season":
        clean_a = normalize_season_name(clean_a)
        clean_b = normalize_season_name(clean_b)

    # Comparing two lakes ignores any outer lake_name filter so neither lake is wiped out.
    clean_lake = (
        None
        if resolved_mode == "lake"
        else (lake_name.strip() if lake_name and lake_name.strip() else None)
    )

    if resolved_mode == "lake":
        all_sessions = get_all_sessions(db_path=db_path)
        matching_catches = query_catches(lake_names=[clean_a, clean_b], db_path=db_path)

        def _lake_side(side_tag: Literal["A", "B"], val: str) -> ComparisonSide:
            key = val.casefold()
            side_sessions = [
                s for s in all_sessions if str(s.get("lake_name") or "").strip().casefold() == key
            ]
            side_catches = [
                c for c in matching_catches if str(c.get("lake_name") or "").strip().casefold() == key
            ]
            effort = compute_effort_summary(side_sessions, side_catches)
            return _build_side_from_catches(
                label=f"Lake {side_tag}: {val}",
                value=val,
                catches=side_catches,
                effort_safe=True,
                closed_sessions=effort.closed_sessions,
                blank_rate_pct=effort.blank_rate_pct,
                hours_fished=effort.total_hours_fished,
                hours_per_fish=effort.hours_per_fish,
            )

        side_a = _lake_side("A", clean_a)
        side_b = _lake_side("B", clean_b)
    elif resolved_mode == "season":
        scoped_sessions = get_all_sessions(lake_name=clean_lake, db_path=db_path)
        scoped_catches = query_catches(lake_name=clean_lake, db_path=db_path)

        def _season_side(side_tag: Literal["A", "B"], val: str) -> ComparisonSide:
            # Credit session effort to the trip's start-date season, passing all scoped catches
            # so cross-season trips (e.g. 31 May -> 2 Jun) are not falsely flagged as blanks.
            side_sessions = [
                s for s in scoped_sessions if uk_meteorological_season(s.get("start_time")) == val
            ]
            side_catches = [
                c for c in scoped_catches if uk_meteorological_season(c.get("caught_at")) == val
            ]
            effort = compute_effort_summary(side_sessions, scoped_catches)
            return _build_side_from_catches(
                label=f"Season {side_tag}: {val}",
                value=val,
                catches=side_catches,
                effort_safe=True,
                closed_sessions=effort.closed_sessions,
                blank_rate_pct=effort.blank_rate_pct,
                hours_fished=effort.total_hours_fished,
                hours_per_fish=effort.hours_per_fish,
            )

        side_a = _season_side("A", clean_a)
        side_b = _season_side("B", clean_b)
    elif resolved_mode == "swim":
        scoped_sessions = get_all_sessions(lake_name=clean_lake, db_path=db_path)
        scoped_stints = get_all_swim_stints(lake_name=clean_lake, db_path=db_path)
        matching_catches = query_catches(
            lake_name=clean_lake,
            swim_names=[clean_a, clean_b],
            db_path=db_path,
        )
        closed_session_ids = {
            int(s["id"])
            for s in scoped_sessions
            if duration_hours(s.get("start_time"), s.get("end_time")) is not None
        }

        def _swim_side(side_tag: Literal["A", "B"], val: str) -> ComparisonSide:
            key = val.casefold()
            side_catches = [
                c for c in matching_catches if str(c.get("swim_name") or "").strip().casefold() == key
            ]
            hours_fished, hpf = _compute_swim_side_effort(
                swim_value=val,
                scoped_stints=scoped_stints,
                closed_session_ids=closed_session_ids,
                side_catches=side_catches,
            )
            return _build_side_from_catches(
                label=f"Swim {side_tag}: {val}",
                value=val,
                catches=side_catches,
                effort_safe=True,
                closed_sessions=None,
                blank_rate_pct=None,
                hours_fished=hours_fished,
                hours_per_fish=hpf,
            )

        side_a = _swim_side("A", clean_a)
        side_b = _swim_side("B", clean_b)
    elif resolved_mode == "bait":
        matching_catches = query_catches(
            lake_name=clean_lake,
            baits=[clean_a, clean_b],
            db_path=db_path,
        )

        def _bait_side(side_tag: Literal["A", "B"], val: str) -> ComparisonSide:
            key = val.casefold()
            side_catches = [
                c for c in matching_catches if str(c.get("bait") or "").strip().casefold() == key
            ]
            return _build_side_from_catches(
                label=f"Bait {side_tag}: {val}",
                value=val,
                catches=side_catches,
                effort_safe=False,
            )

        side_a = _bait_side("A", clean_a)
        side_b = _bait_side("B", clean_b)
    else:
        matching_catches = query_catches(
            lake_name=clean_lake,
            moon_phases=[clean_a, clean_b],
            db_path=db_path,
        )

        def _moon_side(side_tag: Literal["A", "B"], val: str) -> ComparisonSide:
            key = val.casefold()
            side_catches = [
                c
                for c in matching_catches
                if str(c.get("moon_phase") or "").strip().casefold() == key
            ]
            return _build_side_from_catches(
                label=f"Moon {side_tag}: {val}",
                value=val,
                catches=side_catches,
                effort_safe=False,
            )

        side_a = _moon_side("A", clean_a)
        side_b = _moon_side("B", clean_b)

    return ComparisonSummary(
        mode=resolved_mode,
        lake_scope=clean_lake,
        side_a=side_a,
        side_b=side_b,
    )


def build_nlq_scope_id(db_path: Path | str | None, *, is_demo_mode: bool = False) -> str:
    """Derive a stable environment scope identifier so NLQ caches never cross DB boundaries."""
    prefix = "demo" if is_demo_mode else "env"
    target = str(Path(db_path).resolve()) if db_path is not None else "live_default"
    return f"{prefix}:{target}"


def get_demo_nlq_remaining(
    state: MutableMapping[str, Any],
    *,
    is_demo_mode: bool,
) -> int | None:
    """Return remaining live AI questions for Demo Mode, or None when uncapped (Live/Test)."""
    if not is_demo_mode:
        return None
    used = int(state.get(DEMO_NLQ_USED_COUNT_KEY, 0))
    return max(0, DEMO_NLQ_MAX_QUESTIONS - used)


def clear_nlq_state(state: MutableMapping[str, Any]) -> None:
    """Clear the currently displayed NLQ result while preserving Demo quota accounting."""
    state.pop(NLQ_ACTIVE_PAYLOAD_KEY, None)


def submit_nlq_preset(
    state: MutableMapping[str, Any],
    preset_id: str,
    *,
    db_path: Path | str | None,
    primary_unit: str = "lb",
    include_figure: bool = True,
) -> NLQExecutionResult:
    """Run a local zero-API-call preset chip and store its spec for live unit-aware rerenders."""
    result = run_nlq_preset(
        preset_id,
        db_path=db_path,
        primary_unit=primary_unit,
        include_figure=include_figure,
    )
    state[NLQ_ACTIVE_PAYLOAD_KEY] = {
        "source": "preset",
        "question": result.question,
        "spec": result.spec,
        "from_cache": False,
        "error": None,
        "error_code": None,
    }
    return result


def submit_nlq_question(
    state: MutableMapping[str, Any],
    question: str,
    *,
    db_path: Path | str | None,
    primary_unit: str = "lb",
    is_demo_mode: bool = False,
    config: GeminiConfig | None = None,
    today_uk: str | None = None,
    use_cache: bool = True,
    include_figure: bool = True,
    llm_caller: Callable[[GeminiConfig, str, str, float], NLQQuerySpec | dict[str, Any] | str]
    | None = None,
) -> NLQExecutionResult:
    """Submit a live NLQ question with per-session Demo Mode rate limiting."""
    scope_id = build_nlq_scope_id(db_path, is_demo_mode=is_demo_mode)
    remaining = get_demo_nlq_remaining(state, is_demo_mode=is_demo_mode)
    if remaining is not None and remaining <= 0:
        if use_cache:
            cached = lookup_cached_translation(
                question,
                scope_id,
                config=config,
                today_uk=today_uk,
            )
            if cached is not None and cached.spec is not None:
                cached_result = execute_nlq_spec(
                    cached.spec,
                    db_path=db_path,
                    primary_unit=primary_unit,
                    question=question.strip(),
                    source="ai",
                    from_cache=True,
                    include_figure=include_figure,
                )
                state[NLQ_ACTIVE_PAYLOAD_KEY] = {
                    "source": "ai",
                    "question": cached_result.question,
                    "spec": cached_result.spec,
                    "from_cache": True,
                    "error": cached_result.error,
                    "error_code": cached_result.error_code,
                }
                return cached_result

        limit_msg = (
            f"Demo Mode includes {DEMO_NLQ_MAX_QUESTIONS} live AI questions per session. "
            "All 5 instant preset buttons remain unlimited!"
        )
        state[NLQ_ACTIVE_PAYLOAD_KEY] = {
            "source": "ai",
            "question": question.strip(),
            "spec": None,
            "from_cache": False,
            "error": limit_msg,
            "error_code": "demo_limit_reached",
        }
        return NLQExecutionResult(
            question=question.strip(),
            source="ai",
            spec=None,
            is_supported=False,
            answer=limit_msg,
            filter_pills=(),
            matched_catches=(),
            total_matched=0,
            effort_safe=False,
            figure=None,
            error=limit_msg,
            error_code="demo_limit_reached",
        )

    result = ask_logbook(
        question,
        db_path=db_path,
        scope_id=scope_id,
        primary_unit=primary_unit,
        config=config,
        today_uk=today_uk,
        use_cache=use_cache,
        include_figure=include_figure,
        llm_caller=llm_caller,
    )

    should_charge_demo = (
        is_demo_mode
        and not result.from_cache
        and result.error_code not in {"empty_question", "not_configured"}
    )
    if should_charge_demo:
        state[DEMO_NLQ_USED_COUNT_KEY] = int(state.get(DEMO_NLQ_USED_COUNT_KEY, 0)) + 1

    state[NLQ_ACTIVE_PAYLOAD_KEY] = {
        "source": "ai",
        "question": result.question,
        "spec": result.spec,
        "from_cache": result.from_cache,
        "error": result.error,
        "error_code": result.error_code,
    }
    return result


def resolve_active_nlq_result(
    state: MutableMapping[str, Any],
    *,
    db_path: Path | str | None,
    primary_unit: str = "lb",
    include_figure: bool = True,
) -> NLQExecutionResult | None:
    """Re-execute the active NLQQuerySpec live so unit switches and new catches stay fresh."""
    payload = state.get(NLQ_ACTIVE_PAYLOAD_KEY)
    if not isinstance(payload, dict):
        return None

    spec = payload.get("spec")
    question = str(payload.get("question") or "")
    source = "preset" if payload.get("source") == "preset" else "ai"
    error = payload.get("error")
    error_code = payload.get("error_code")

    if error or not isinstance(spec, NLQQuerySpec):
        return NLQExecutionResult(
            question=question,
            source=source,
            spec=None,
            is_supported=False,
            answer=str(error or "AI search is temporarily unavailable."),
            filter_pills=(),
            matched_catches=(),
            total_matched=0,
            effort_safe=False,
            figure=None,
            from_cache=bool(payload.get("from_cache")),
            error=str(error) if error else None,
            error_code=str(error_code) if error_code else None,
        )

    return execute_nlq_spec(
        spec,
        db_path=db_path,
        primary_unit=primary_unit,
        question=question,
        source=source,
        from_cache=bool(payload.get("from_cache")),
        include_figure=include_figure,
    )
