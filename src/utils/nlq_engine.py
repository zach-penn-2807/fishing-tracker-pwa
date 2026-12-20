"""Pure headless deterministic NLQ execution engine, local presets, and chart router.

Zero Streamlit imports — takes a validated NLQQuerySpec (from Gemini or a local preset),
executes deterministic DB + analytics queries against an explicit db_path, and returns
a ready-to-render NLQExecutionResult for Step 10 and the Phase 5 UI overhaul.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import plotly.graph_objects as go

from src.database.db import (
    get_all_sessions,
    get_all_swim_stints,
    get_tackle_options,
    query_catches,
)
from src.utils.analytics import (
    UNSPECIFIED_LABEL,
    AnalyticsSnapshot,
    CategoryStat,
    build_analytics_snapshot,
)
from src.utils.analytics_charts import (
    CHART_THEME,
    build_bait_rig_heatmap,
    build_category_bar_chart,
    build_hourly_bites_chart,
    build_pb_progression_chart,
    build_swim_efficiency_chart,
    build_weight_distribution_chart,
)
from src.utils.formatting import (
    GRAMS_PER_OZ,
    OZ_PER_LB,
    format_carp_ratio,
    format_weight,
    kg_to_grams,
    normalize_weight_unit,
)
from src.utils.nlq import (
    GeminiConfig,
    NLQQuerySpec,
    NLQVocabulary,
    SortMetric,
    load_gemini_config,
    lookup_cached_translation,
    translate_question,
)

_GRAMS_PER_LB = GRAMS_PER_OZ * OZ_PER_LB


@dataclass(frozen=True)
class NLQPreset:
    """Zero-API-call local starter question chip."""

    id: str
    label: str
    spec: NLQQuerySpec


@dataclass(frozen=True)
class NLQExecutionResult:
    """Complete UI-agnostic NLQ response payload for Explore and Phase 5 UI."""

    question: str
    source: Literal["ai", "preset"]
    spec: NLQQuerySpec | None
    is_supported: bool
    answer: str
    filter_pills: tuple[str, ...]
    matched_catches: tuple[dict[str, Any], ...]
    total_matched: int
    effort_safe: bool
    figure: go.Figure | None
    from_cache: bool = False
    error: str | None = None
    error_code: str | None = None
    chart_kind: str | None = None
    chart_data: dict[str, Any] | None = None
    headline_stats: dict[str, Any] | None = None


NLQ_PRESETS: tuple[NLQPreset, ...] = (
    NLQPreset(
        id="best_moon_phases",
        label="Best moon phases",
        spec=NLQQuerySpec(
            aggregation_intent="leaderboard_moon",
            sort_metric="count",
            recommended_chart="moon_phase",
        ),
    ),
    NLQPreset(
        id="top_swims",
        label="Top swims by catch rate",
        spec=NLQQuerySpec(
            aggregation_intent="leaderboard_swim",
            sort_metric="count",
            recommended_chart="swim_efficiency",
        ),
    ),
    NLQPreset(
        id="biggest_5_mirrors",
        label="Biggest 5 mirrors",
        spec=NLQQuerySpec(
            carp_type="Mirror",
            aggregation_intent="top_catches",
            sort_metric="max_weight",
            limit=5,
            recommended_chart="weight_distribution",
        ),
    ),
    NLQPreset(
        id="best_bite_hours",
        label="Best bite hours (UK time)",
        spec=NLQQuerySpec(
            aggregation_intent="hourly_bites",
            sort_metric="count",
            recommended_chart="hourly_bites",
        ),
    ),
    NLQPreset(
        id="winning_bait_rig",
        label="Winning Bait × Rig combos",
        spec=NLQQuerySpec(
            aggregation_intent="bait_rig_matrix",
            sort_metric="count",
            recommended_chart="bait_rig_heatmap",
        ),
    ),
)

_PRESETS_BY_ID: dict[str, NLQPreset] = {preset.id: preset for preset in NLQ_PRESETS}


def spec_weight_to_grams(value: float | None, unit: str | None) -> int | None:
    """Convert a Pydantic spec weight value + unit into canonical integer grams."""
    if value is None:
        return None
    if unit == "kg":
        return kg_to_grams(float(value))
    return int(round(float(value) * _GRAMS_PER_LB))


def is_effort_safe_spec(spec: NLQQuerySpec) -> bool:
    """Return True only when session-level effort stats (Blank %, Hours/Fish) are valid."""
    catch_level_fields = (
        spec.swim_name,
        spec.carp_type,
        spec.rod,
        spec.bait,
        spec.rig,
        spec.moon_phase,
        spec.pressure_trend,
        spec.wind_direction,
        spec.min_weight_value,
        spec.max_weight_value,
        spec.date_from,
        spec.date_to,
    )
    return all(field is None for field in catch_level_fields)


def load_nlq_vocabulary(
    *,
    db_path: Path | str | None,
    scope_id: str,
) -> NLQVocabulary:
    """Load privacy-safe vocabulary lists strictly from the explicitly provided db_path in 1 conn."""
    tackle = get_tackle_options(db_path=db_path)
    return NLQVocabulary(
        scope_id=scope_id,
        lakes=tuple(tackle["lakes"]),
        swims=tuple(tackle["all_swims"]),
        baits=tuple(tackle["baits"]),
        rigs=tuple(tackle["rigs"]),
    )


def _format_threshold(value: float, unit: str | None) -> str:
    clean_num = f"{value:g}"
    return f"{clean_num} {unit or 'lb'}"


def build_active_filter_pills(spec: NLQQuerySpec) -> tuple[str, ...]:
    """Build compact human-readable filter labels for active query pills in the UI."""
    pills: list[str] = []
    if spec.lake_name:
        pills.append(f"Lake: {spec.lake_name}")
    if spec.swim_name:
        pills.append(f"Swim: {spec.swim_name}")
    if spec.carp_type:
        pills.append(f"Variety: {spec.carp_type}")
    if spec.rod:
        pills.append(f"Rod: {spec.rod}")
    if spec.bait:
        pills.append(f"Bait: {spec.bait}")
    if spec.rig:
        pills.append(f"Rig: {spec.rig}")
    if spec.moon_phase:
        pills.append(f"Moon: {spec.moon_phase}")
    if spec.pressure_trend:
        pills.append(f"Pressure: {spec.pressure_trend}")
    if spec.wind_direction:
        pills.append(f"Wind: {spec.wind_direction}")
    if spec.min_weight_value is not None:
        pills.append(f"Weight: ≥ {_format_threshold(spec.min_weight_value, spec.min_weight_unit)}")
    if spec.max_weight_value is not None:
        pills.append(f"Weight: ≤ {_format_threshold(spec.max_weight_value, spec.max_weight_unit)}")
    if spec.date_from and spec.date_to:
        pills.append(f"Dates: {spec.date_from} to {spec.date_to}")
    elif spec.date_from:
        pills.append(f"From: {spec.date_from}")
    elif spec.date_to:
        pills.append(f"To: {spec.date_to}")
    return tuple(pills)


def _rank_category_stats(
    stats: Sequence[CategoryStat],
    sort_metric: SortMetric,
) -> list[CategoryStat]:
    """Order CategoryStat rows by count, max_weight, or avg_weight (Unspecified last)."""

    def _key(stat: CategoryStat) -> tuple[Any, ...]:
        is_unspec = stat.label == UNSPECIFIED_LABEL
        if sort_metric == "max_weight":
            return (is_unspec, -stat.max_grams, -stat.catches, stat.label.casefold())
        if sort_metric == "avg_weight":
            return (is_unspec, -stat.avg_grams, -stat.catches, stat.label.casefold())
        return (is_unspec, -stat.catches, -stat.max_grams, stat.label.casefold())

    return sorted(stats, key=_key)


def _pick_winner(
    stats: Sequence[CategoryStat],
    sort_metric: SortMetric,
) -> CategoryStat | None:
    ranked = _rank_category_stats(stats, sort_metric)
    for stat in ranked:
        if stat.catches > 0 and stat.label != UNSPECIFIED_LABEL:
            return stat
    return None


def _metric_phrase(sort_metric: SortMetric) -> str:
    if sort_metric == "max_weight":
        return "for biggest fish"
    if sort_metric == "avg_weight":
        return "for highest average weight"
    return "by catch count"


def _build_leaderboard_answer(
    label_noun: str,
    stats: Sequence[CategoryStat],
    *,
    total_catches: int,
    sort_metric: SortMetric,
    primary_unit: str,
    include_effort: bool = False,
) -> str:
    winner = _pick_winner(stats, sort_metric)
    if winner is None:
        return (
            f"Found {total_catches} matching catches, but none have {label_noun} recorded yet."
        )
    pb_str = format_weight(winner.max_grams, primary_unit, show_secondary=False)
    avg_str = format_weight(winner.avg_grams, primary_unit, show_secondary=False)
    effort_bit = ""
    if include_effort and winner.hours_per_fish is not None:
        effort_bit = f", {winner.hours_per_fish:.1f} h/fish"
    return (
        f"Across **{total_catches}** matching catches, **{winner.label}** leads "
        f"{_metric_phrase(sort_metric)} with **{winner.catches}** "
        f"{'catch' if winner.catches == 1 else 'catches'} "
        f"(PB **{pb_str}**, avg **{avg_str}**{effort_bit})."
    )


def _build_answer_text(
    spec: NLQQuerySpec,
    snapshot: AnalyticsSnapshot,
    matched_catches: Sequence[dict[str, Any]],
    *,
    display_catches: Sequence[dict[str, Any]],
    filter_pills: Sequence[str],
    effort_safe: bool,
    primary_unit: str,
) -> str:
    total = len(matched_catches)
    if total == 0:
        if filter_pills:
            return (
                f"No catches matched your filters ({', '.join(filter_pills)}). "
                "Try broadening the question or clearing a filter."
            )
        return "No catches logged in this scope yet."

    intent = spec.aggregation_intent
    unit = normalize_weight_unit(primary_unit)
    summary = snapshot.summary

    if intent == "top_catches":
        top = display_catches[0]
        top_wt = format_weight(int(top["weight_grams"]), unit, show_secondary=False)
        shown = len(display_catches)
        return (
            f"Found **{total}** matching {'catch' if total == 1 else 'catches'} "
            f"(showing top **{shown}**). Heaviest: **{top_wt}** {top['carp_type']} "
            f"from *{top['lake_name']} — {top['swim_name']}*."
        )

    if intent == "leaderboard_bait":
        return _build_leaderboard_answer(
            "bait",
            snapshot.bait_leaderboard,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
        )
    if intent == "leaderboard_rig":
        return _build_leaderboard_answer(
            "rig",
            snapshot.rig_leaderboard,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
        )
    if intent == "leaderboard_swim":
        return _build_leaderboard_answer(
            "swim",
            snapshot.swim_efficiency,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
            include_effort=effort_safe,
        )
    if intent == "leaderboard_rod":
        return _build_leaderboard_answer(
            "rod",
            snapshot.rod_breakdown,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
        )
    if intent == "leaderboard_moon":
        return _build_leaderboard_answer(
            "moon phase",
            snapshot.moon_phase_breakdown,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
        )
    if intent == "leaderboard_pressure":
        return _build_leaderboard_answer(
            "barometric pressure trend",
            snapshot.pressure_trend_breakdown,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
        )
    if intent == "leaderboard_wind":
        return _build_leaderboard_answer(
            "wind direction",
            snapshot.wind_direction_breakdown,
            total_catches=total,
            sort_metric=spec.sort_metric,
            primary_unit=unit,
        )

    if intent == "bait_rig_matrix":
        if not snapshot.bait_rig_matrix:
            return (
                f"Found **{total}** matching catches, but none record both Bait and Rig together yet."
            )
        ordered_cells = sorted(
            snapshot.bait_rig_matrix,
            key=(
                (lambda c: (-c.max_grams, -c.catches))
                if spec.sort_metric == "max_weight"
                else (lambda c: (-c.avg_grams, -c.catches))
                if spec.sort_metric == "avg_weight"
                else (lambda c: (-c.catches, -c.max_grams))
            ),
        )
        best = ordered_cells[0]
        pb_str = format_weight(best.max_grams, unit, show_secondary=False)
        return (
            f"Top pairing {_metric_phrase(spec.sort_metric)}: **{best.bait} + {best.rig}** "
            f"with **{best.catches}** {'catch' if best.catches == 1 else 'catches'} "
            f"(PB **{pb_str}**)."
        )

    if intent == "hourly_bites":
        peak = max(snapshot.hourly_bites_uk, key=lambda b: (b.catches, -b.hour))
        return (
            f"Across **{total}** matching catches, your peak bite window is "
            f"**{peak.hour:02d}:00–{peak.hour:02d}:59 UK time** with **{peak.catches}** "
            f"{'catch' if peak.catches == 1 else 'catches'}."
        )

    if intent == "pb_progression":
        pb_str = format_weight(summary.personal_best_grams, unit, show_secondary=False)
        milestones = len(snapshot.pb_progression)
        return (
            f"Current Personal Best across **{total}** matching catches is **{pb_str}** "
            f"({milestones} PB {'milestone' if milestones == 1 else 'milestones'} logged)."
        )

    pb_str = format_weight(summary.personal_best_grams, unit, show_secondary=False)
    avg_str = format_weight(summary.average_weight_grams, unit, show_secondary=False)
    ratio = format_carp_ratio(summary.mirror_count, summary.common_count)
    base = (
        f"Found **{total}** matching {'catch' if total == 1 else 'catches'} "
        f"(PB **{pb_str}**, avg **{avg_str}**, ratio **{ratio}**)."
    )
    if effort_safe and summary.closed_sessions > 0 and summary.hours_per_fish is not None:
        return (
            f"{base} Across **{summary.total_hours_fished:.1f}h** of closed sessions, "
            f"you average **{summary.hours_per_fish:.1f} h/fish**."
        )
    return base


def _serialize_category_stats(stats: Sequence[CategoryStat]) -> list[dict[str, Any]]:
    """Serialize CategoryStat rows into JSON-friendly dicts using canonical integer grams."""
    return [
        {
            "label": stat.label,
            "catches": int(stat.catches),
            "mirrors": int(stat.mirrors),
            "commons": int(stat.commons),
            "max_grams": int(stat.max_grams),
            "avg_grams": int(stat.avg_grams),
            "hours_fished": stat.hours_fished,
            "hours_per_fish": stat.hours_per_fish,
        }
        for stat in stats
    ]


def _build_chart_payload(
    spec: NLQQuerySpec,
    snapshot: AnalyticsSnapshot,
) -> tuple[str | None, dict[str, Any] | None]:
    """Build pure JSON-serializable chart metadata from an AnalyticsSnapshot (zero Plotly)."""
    chart = spec.recommended_chart
    if chart == "none" or snapshot.summary.total_catches == 0:
        return None, None

    if chart == "pb_progression":
        return chart, {
            "points": [
                {
                    "caught_at": pt.caught_at,
                    "weight_grams": int(pt.weight_grams),
                    "carp_type": pt.carp_type,
                    "lake_name": pt.lake_name,
                    "swim_name": pt.swim_name,
                }
                for pt in snapshot.pb_progression
            ]
        }
    if chart == "hourly_bites":
        return chart, {
            "buckets": [
                {"hour": int(bucket.hour), "catches": int(bucket.catches)}
                for bucket in snapshot.hourly_bites_uk
            ]
        }
    if chart == "weight_distribution":
        return chart, {
            "weights_grams": [int(w) for w in snapshot.weight_grams_list],
        }
    if chart == "swim_efficiency":
        ranked = _rank_category_stats(snapshot.swim_efficiency, spec.sort_metric)
        return chart, {
            "sort_metric": spec.sort_metric,
            "items": _serialize_category_stats(ranked),
        }
    if chart == "rod_breakdown":
        return chart, {"items": _serialize_category_stats(snapshot.rod_breakdown)}
    if chart == "bait_leaderboard":
        ranked = _rank_category_stats(snapshot.bait_leaderboard, spec.sort_metric)
        return chart, {
            "sort_metric": spec.sort_metric,
            "items": _serialize_category_stats(ranked),
        }
    if chart == "rig_leaderboard":
        ranked = _rank_category_stats(snapshot.rig_leaderboard, spec.sort_metric)
        return chart, {
            "sort_metric": spec.sort_metric,
            "items": _serialize_category_stats(ranked),
        }
    if chart == "bait_rig_heatmap":
        return chart, {
            "sort_metric": spec.sort_metric,
            "cells": [
                {
                    "bait": cell.bait,
                    "rig": cell.rig,
                    "catches": int(cell.catches),
                    "max_grams": int(cell.max_grams),
                    "avg_grams": int(cell.avg_grams),
                }
                for cell in snapshot.bait_rig_matrix
            ],
        }
    if chart == "pressure_trend":
        return chart, {"items": _serialize_category_stats(snapshot.pressure_trend_breakdown)}
    if chart == "wind_direction":
        return chart, {"items": _serialize_category_stats(snapshot.wind_direction_breakdown)}
    if chart == "moon_phase":
        return chart, {"items": _serialize_category_stats(snapshot.moon_phase_breakdown)}
    return None, None


def _build_headline_stats(
    spec: NLQQuerySpec,
    snapshot: AnalyticsSnapshot,
    matched_catches: Sequence[dict[str, Any]],
    *,
    display_catches: Sequence[dict[str, Any]],
    effort_safe: bool,
) -> dict[str, Any]:
    """Build JSON-serializable canonical-gram KPIs and intent winner metadata."""
    total = len(matched_catches)
    summary = snapshot.summary
    has_closed_effort = effort_safe and summary.closed_sessions > 0

    winner: dict[str, Any] | None = None
    if total > 0:
        intent = spec.aggregation_intent
        if intent == "top_catches" and display_catches:
            top = display_catches[0]
            winner = {
                "catch_id": int(top["id"]) if top.get("id") is not None else None,
                "carp_type": str(top["carp_type"]),
                "weight_grams": int(top["weight_grams"]),
                "lake_name": str(top["lake_name"]),
                "swim_name": str(top["swim_name"]),
                "caught_at": str(top["caught_at"]),
            }
        elif intent in {
            "leaderboard_bait",
            "leaderboard_rig",
            "leaderboard_swim",
            "leaderboard_rod",
            "leaderboard_moon",
            "leaderboard_pressure",
            "leaderboard_wind",
        }:
            stats_map: dict[str, Sequence[CategoryStat]] = {
                "leaderboard_bait": snapshot.bait_leaderboard,
                "leaderboard_rig": snapshot.rig_leaderboard,
                "leaderboard_swim": snapshot.swim_efficiency,
                "leaderboard_rod": snapshot.rod_breakdown,
                "leaderboard_moon": snapshot.moon_phase_breakdown,
                "leaderboard_pressure": snapshot.pressure_trend_breakdown,
                "leaderboard_wind": snapshot.wind_direction_breakdown,
            }
            best_stat = _pick_winner(stats_map[intent], spec.sort_metric)
            if best_stat is not None:
                winner = {
                    "label": best_stat.label,
                    "catches": int(best_stat.catches),
                    "max_grams": int(best_stat.max_grams),
                    "avg_grams": int(best_stat.avg_grams),
                }
                if intent == "leaderboard_swim" and effort_safe:
                    winner["hours_per_fish"] = best_stat.hours_per_fish
        elif intent == "bait_rig_matrix" and snapshot.bait_rig_matrix:
            ordered_cells = sorted(
                snapshot.bait_rig_matrix,
                key=(
                    (lambda c: (-c.max_grams, -c.catches))
                    if spec.sort_metric == "max_weight"
                    else (lambda c: (-c.avg_grams, -c.catches))
                    if spec.sort_metric == "avg_weight"
                    else (lambda c: (-c.catches, -c.max_grams))
                ),
            )
            best_cell = ordered_cells[0]
            winner = {
                "label": f"{best_cell.bait} + {best_cell.rig}",
                "bait": best_cell.bait,
                "rig": best_cell.rig,
                "catches": int(best_cell.catches),
                "max_grams": int(best_cell.max_grams),
                "avg_grams": int(best_cell.avg_grams),
            }
        elif intent == "hourly_bites" and snapshot.hourly_bites_uk:
            peak = max(snapshot.hourly_bites_uk, key=lambda b: (b.catches, -b.hour))
            winner = {
                "hour": int(peak.hour),
                "label": f"{peak.hour:02d}:00–{peak.hour:02d}:59 UK time",
                "catches": int(peak.catches),
            }
        elif intent == "pb_progression":
            winner = {
                "pb_grams": int(summary.personal_best_grams),
                "milestones": len(snapshot.pb_progression),
            }

    return {
        "total_catches": total,
        "pb_grams": int(summary.personal_best_grams) if total > 0 else None,
        "avg_grams": int(summary.average_weight_grams) if total > 0 else None,
        "mirror_count": int(summary.mirror_count),
        "common_count": int(summary.common_count),
        "effort_safe": effort_safe,
        "total_hours_fished": summary.total_hours_fished if has_closed_effort else None,
        "hours_per_fish": summary.hours_per_fish if has_closed_effort else None,
        "blank_rate_pct": summary.blank_rate_pct if has_closed_effort else None,
        "winner": winner,
    }


def _build_recommended_figure(
    spec: NLQQuerySpec,
    snapshot: AnalyticsSnapshot,
    primary_unit: str,
) -> go.Figure | None:
    chart = spec.recommended_chart
    if chart == "none" or snapshot.summary.total_catches == 0:
        return None
    unit = normalize_weight_unit(primary_unit)

    if chart == "pb_progression":
        return build_pb_progression_chart(snapshot.pb_progression, primary_unit=unit)
    if chart == "hourly_bites":
        return build_hourly_bites_chart(snapshot.hourly_bites_uk)
    if chart == "weight_distribution":
        return build_weight_distribution_chart(snapshot.weight_grams_list, primary_unit=unit)
    if chart == "swim_efficiency":
        ranked = _rank_category_stats(snapshot.swim_efficiency, spec.sort_metric)
        return build_swim_efficiency_chart(ranked, primary_unit=unit)
    if chart == "rod_breakdown":
        return build_category_bar_chart(
            snapshot.rod_breakdown,
            title="Rod Distribution",
            primary_unit=unit,
            horizontal=False,
            color=CHART_THEME["secondary"],
        )
    if chart == "bait_leaderboard":
        ranked = _rank_category_stats(snapshot.bait_leaderboard, spec.sort_metric)
        return build_category_bar_chart(ranked, title="Top Baits", primary_unit=unit)
    if chart == "rig_leaderboard":
        ranked = _rank_category_stats(snapshot.rig_leaderboard, spec.sort_metric)
        return build_category_bar_chart(
            ranked,
            title="Top Rigs",
            primary_unit=unit,
            color=CHART_THEME["secondary"],
        )
    if chart == "bait_rig_heatmap":
        return build_bait_rig_heatmap(snapshot.bait_rig_matrix, primary_unit=unit)
    if chart == "pressure_trend":
        return build_category_bar_chart(
            snapshot.pressure_trend_breakdown,
            title="Barometric Pressure Trend",
            primary_unit=unit,
            horizontal=False,
            color=CHART_THEME["accent"],
        )
    if chart == "wind_direction":
        return build_category_bar_chart(
            snapshot.wind_direction_breakdown,
            title="Wind Direction",
            primary_unit=unit,
            horizontal=False,
            color=CHART_THEME["secondary"],
        )
    if chart == "moon_phase":
        return build_category_bar_chart(
            snapshot.moon_phase_breakdown,
            title="Moon Phase Breakdown",
            primary_unit=unit,
            horizontal=False,
            color=CHART_THEME["primary"],
        )
    return None


def execute_nlq_spec(
    spec: NLQQuerySpec,
    *,
    db_path: Path | str | None,
    primary_unit: str = "lb",
    question: str = "",
    source: Literal["ai", "preset"] = "ai",
    from_cache: bool = False,
    include_figure: bool = True,
) -> NLQExecutionResult:
    """Execute a validated NLQQuerySpec deterministically against an explicit db_path."""
    if not spec.is_supported:
        return NLQExecutionResult(
            question=question,
            source=source,
            spec=spec,
            is_supported=False,
            answer=spec.unsupported_reason
            or "I can only answer read-only questions about your fishing logbook.",
            filter_pills=(),
            matched_catches=(),
            total_matched=0,
            effort_safe=False,
            figure=None,
            from_cache=from_cache,
        )

    min_grams = spec_weight_to_grams(spec.min_weight_value, spec.min_weight_unit)
    max_grams = spec_weight_to_grams(spec.max_weight_value, spec.max_weight_unit)

    matched = query_catches(
        lake_name=spec.lake_name,
        swim_name=spec.swim_name,
        carp_type=spec.carp_type,
        rod=spec.rod,
        moon_phase=spec.moon_phase,
        min_grams=min_grams,
        max_grams=max_grams,
        db_path=db_path,
        bait=spec.bait,
        rig=spec.rig,
        pressure_trend=spec.pressure_trend,
        wind_direction=spec.wind_direction,
        date_from=spec.date_from,
        date_to=spec.date_to,
        inclusive_weight=True,
    )

    effort_safe = is_effort_safe_spec(spec)
    sessions = get_all_sessions(db_path=db_path) if effort_safe else []
    stints = (
        get_all_swim_stints(lake_name=spec.lake_name, db_path=db_path)
        if effort_safe
        else []
    )
    snapshot = build_analytics_snapshot(
        sessions,
        stints,
        matched,
        lake_name=spec.lake_name if effort_safe else None,
    )

    if spec.aggregation_intent == "top_catches":
        ordered_catches = sorted(
            matched,
            key=lambda c: (-int(c.get("weight_grams") or 0), str(c.get("caught_at") or "")),
        )
        display_catches = ordered_catches[: (spec.limit or 5)]
    elif spec.limit is not None:
        display_catches = matched[: spec.limit]
    else:
        display_catches = matched

    filter_pills = build_active_filter_pills(spec)
    answer = _build_answer_text(
        spec,
        snapshot,
        matched,
        display_catches=display_catches,
        filter_pills=filter_pills,
        effort_safe=effort_safe,
        primary_unit=primary_unit,
    )
    figure = (
        _build_recommended_figure(spec, snapshot, primary_unit=primary_unit)
        if include_figure
        else None
    )
    chart_kind, chart_data = _build_chart_payload(spec, snapshot)
    headline_stats = _build_headline_stats(
        spec,
        snapshot,
        matched,
        display_catches=display_catches,
        effort_safe=effort_safe,
    )

    return NLQExecutionResult(
        question=question,
        source=source,
        spec=spec,
        is_supported=True,
        answer=answer,
        filter_pills=filter_pills,
        matched_catches=tuple(display_catches),
        total_matched=len(matched),
        effort_safe=effort_safe,
        figure=figure,
        from_cache=from_cache,
        chart_kind=chart_kind,
        chart_data=chart_data,
        headline_stats=headline_stats,
    )


def run_nlq_preset(
    preset_id: str,
    *,
    db_path: Path | str | None,
    primary_unit: str = "lb",
    include_figure: bool = True,
) -> NLQExecutionResult:
    """Execute one of the 5 local zero-API-call preset chips."""
    preset = _PRESETS_BY_ID.get(preset_id)
    if preset is None:
        raise KeyError(f"Unknown NLQ preset: {preset_id}")
    return execute_nlq_spec(
        preset.spec,
        db_path=db_path,
        primary_unit=primary_unit,
        question=preset.label,
        source="preset",
        from_cache=False,
        include_figure=include_figure,
    )


def ask_logbook(
    question: str,
    *,
    db_path: Path | str | None,
    scope_id: str,
    primary_unit: str = "lb",
    config: GeminiConfig | None = None,
    today_uk: str | None = None,
    use_cache: bool = True,
    include_figure: bool = True,
    llm_caller: Callable[[GeminiConfig, str, str, float], NLQQuerySpec | dict[str, Any] | str]
    | None = None,
) -> NLQExecutionResult:
    """End-to-end NLQ pipeline: fast-path cache -> scoped vocabulary -> translate -> execute."""
    cleaned_q = question.strip()
    if not cleaned_q:
        empty_msg = "Please type a question about your fishing logbook."
        return NLQExecutionResult(
            question="",
            source="ai",
            spec=None,
            is_supported=False,
            answer=empty_msg,
            filter_pills=(),
            matched_catches=(),
            total_matched=0,
            effort_safe=False,
            figure=None,
            from_cache=False,
            error=empty_msg,
            error_code="empty_question",
        )

    active_config = config if config is not None else load_gemini_config()
    if active_config is None:
        not_configured_msg = (
            "AI search is not configured right now. Use the instant presets instead."
        )
        return NLQExecutionResult(
            question=cleaned_q,
            source="ai",
            spec=None,
            is_supported=False,
            answer=not_configured_msg,
            filter_pills=(),
            matched_catches=(),
            total_matched=0,
            effort_safe=False,
            figure=None,
            from_cache=False,
            error=not_configured_msg,
            error_code="not_configured",
        )

    translation = (
        lookup_cached_translation(
            cleaned_q,
            scope_id,
            config=active_config,
            today_uk=today_uk,
        )
        if use_cache
        else None
    )
    if translation is None:
        vocabulary = load_nlq_vocabulary(db_path=db_path, scope_id=scope_id)
        translation = translate_question(
            cleaned_q,
            vocabulary,
            config=active_config,
            today_uk=today_uk,
            use_cache=use_cache,
            llm_caller=llm_caller,
        )
    if translation.error or translation.spec is None:
        return NLQExecutionResult(
            question=cleaned_q,
            source="ai",
            spec=None,
            is_supported=False,
            answer=translation.error or "AI search is temporarily unavailable.",
            filter_pills=(),
            matched_catches=(),
            total_matched=0,
            effort_safe=False,
            figure=None,
            from_cache=translation.from_cache,
            error=translation.error,
            error_code=translation.error_code,
        )

    return execute_nlq_spec(
        translation.spec,
        db_path=db_path,
        primary_unit=primary_unit,
        question=cleaned_q,
        source="ai",
        from_cache=translation.from_cache,
        include_figure=include_figure,
    )