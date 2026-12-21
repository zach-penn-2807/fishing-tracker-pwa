"""Explore tab: thin Streamlit UI over analytics.py, analytics_charts.py, and nlq_engine.py."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
import streamlit as st

from src.database.db import (
    get_all_sessions,
    get_known_baits,
    get_known_lakes,
    get_known_rigs,
    get_swims_for_lake,
    query_catches,
    summarize_catches,
)
from src.services.analytics_service import (
    ALL_LAKES_OPTION,
    DEMO_NLQ_MAX_QUESTIONS,
    DEMO_NLQ_USED_COUNT_KEY,
    NLQ_ACTIVE_PAYLOAD_KEY,
    NLQ_QUESTION_INPUT_KEY,
    NLQ_TRANSIENT_STATE_KEYS,
    ComparisonSide,
    build_analytics_lake_options,
    build_comparison_summary,
    build_nlq_scope_id,
    clear_nlq_state,
    format_effort_kpis,
    get_demo_nlq_remaining,
    load_analytics_snapshot,
    resolve_active_nlq_result,
    resolve_selected_lake_scope,
    submit_nlq_preset,
    submit_nlq_question,
)
from src.ui.formatting import (
    format_carp_ratio,
    format_weight,
    kg_to_grams,
    lb_oz_to_grams,
)
from src.utils.analytics import AnalyticsSnapshot
from src.utils.analytics_charts import (
    CHART_THEME,
    build_bait_rig_heatmap,
    build_category_bar_chart,
    build_hourly_bites_chart,
    build_pb_progression_chart,
    build_swim_efficiency_chart,
    build_weight_distribution_chart,
)
from src.utils.moon import MOON_PHASES, format_moon_label
from src.utils.nlq import load_gemini_config
from src.utils.nlq_engine import NLQ_PRESETS

_PLOTLY_CONFIG: dict[str, Any] = {"displayModeBar": False}

__all__ = [
    "ALL_LAKES_OPTION",
    "DEMO_NLQ_MAX_QUESTIONS",
    "DEMO_NLQ_USED_COUNT_KEY",
    "NLQ_ACTIVE_PAYLOAD_KEY",
    "NLQ_QUESTION_INPUT_KEY",
    "NLQ_TRANSIENT_STATE_KEYS",
    "build_analytics_lake_options",
    "build_comparison_summary",
    "build_nlq_scope_id",
    "clear_nlq_state",
    "format_effort_kpis",
    "get_demo_nlq_remaining",
    "load_analytics_snapshot",
    "render_analytics_tab",
    "resolve_active_nlq_result",
    "resolve_selected_lake_scope",
    "submit_nlq_preset",
    "submit_nlq_question",
]


def _render_chart(fig: go.Figure, *, key: str) -> None:
    """Render a Plotly figure with consistent mobile-friendly configuration."""
    st.plotly_chart(fig, width="stretch", config=_PLOTLY_CONFIG, key=key)


def _render_ask_logbook_section(
    *,
    primary_unit: str,
    db_path: Path | str | None,
    is_demo_mode: bool,
) -> None:
    """Render the thin 'Ask Your Logbook' NLQ search bar, 5 preset chips, and answer card."""
    st.subheader("Ask Your Logbook")
    gemini_cfg = load_gemini_config()
    remaining = get_demo_nlq_remaining(st.session_state, is_demo_mode=is_demo_mode)

    if is_demo_mode:
        quota_note = (
            f"Demo Mode: **{remaining} of {DEMO_NLQ_MAX_QUESTIONS}** live AI questions left this session "
            "• Instant preset buttons are unlimited."
        )
        st.caption(quota_note)
    elif gemini_cfg is None:
        st.caption("Instant preset buttons work offline. Add `GEMINI_API_KEY` to enable free-text AI search.")

    with st.form("nlq_ask_form", clear_on_submit=False):
        q_col, btn_col = st.columns([4, 1])
        question_text = q_col.text_input(
            "Ask a question in plain English",
            placeholder="e.g. Biggest mirrors over 20lb on falling pressure?",
            key=NLQ_QUESTION_INPUT_KEY,
            label_visibility="collapsed",
        )
        submitted = btn_col.form_submit_button(
            "Ask",
            type="primary",
            width="stretch",
            disabled=(remaining == 0),
        )

    if submitted:
        submit_nlq_question(
            st.session_state,
            question_text,
            db_path=db_path,
            primary_unit=primary_unit,
            is_demo_mode=is_demo_mode,
            config=gemini_cfg,
        )

    st.caption("Instant presets (no AI quota used):")
    preset_cols = st.columns(len(NLQ_PRESETS))
    for col, preset in zip(preset_cols, NLQ_PRESETS, strict=True):
        if col.button(preset.label, key=f"nlq_preset_{preset.id}", width="stretch"):
            submit_nlq_preset(
                st.session_state,
                preset.id,
                db_path=db_path,
                primary_unit=primary_unit,
            )

    active_result = resolve_active_nlq_result(
        st.session_state,
        db_path=db_path,
        primary_unit=primary_unit,
    )
    if active_result is None:
        return

    with st.container(border=True):
        hdr_col, clr_col = st.columns([5, 1])
        badge = "Instant Preset" if active_result.source == "preset" else "AI Query"
        hdr_col.markdown(f"**{badge}:** {active_result.question}")
        if clr_col.button("Clear", key="nlq_clear_result", width="stretch"):
            clear_nlq_state(st.session_state)
            st.rerun()

        if active_result.error:
            st.warning(active_result.answer)
            return

        if not active_result.is_supported:
            st.info(active_result.answer)
            return

        st.markdown(active_result.answer)
        if active_result.filter_pills:
            st.caption("Active filters: " + " • ".join(f"`{pill}`" for pill in active_result.filter_pills))

        if active_result.figure is not None:
            _render_chart(active_result.figure, key="nlq_result_chart")

        if active_result.spec and active_result.spec.aggregation_intent == "top_catches" and active_result.matched_catches:
            for c in active_result.matched_catches:
                ts_fmt = datetime.fromisoformat(c["caught_at"]).strftime("%d %b %Y %H:%M")
                st.markdown(
                    f"- **{format_weight(int(c['weight_grams']), primary_unit)}** {c['carp_type']} "
                    f"({c['rod']}) @ *{c['lake_name']} — {c['swim_name']}* ({ts_fmt})"
                )


def _render_stats_card(title: str, stats: dict[str, Any], primary_unit: str) -> None:
    """Render a reusable metric card from a summarize_catches()-compatible dict."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        c1, c2, c3 = st.columns(3)
        c1.metric("Total Carp", stats["total"])
        c2.metric(
            "Biggest",
            format_weight(stats["max_grams"], primary_unit, show_secondary=False)
            if stats["max_grams"]
            else "—",
        )
        c3.metric(
            "Average",
            format_weight(stats["avg_grams"], primary_unit, show_secondary=False)
            if stats["avg_grams"]
            else "—",
        )

        st.caption(f"Ratio: **{format_carp_ratio(stats['mirrors'], stats['commons'])}**")
        rod_bits = [
            f"{rod}: {info['total']} ({info['mirrors']}M/{info['commons']}C)"
            for rod, info in stats["rods"].items()
        ]
        st.caption("Rods — " + " • ".join(rod_bits))


def _render_summary_card(title: str, catches: list[dict[str, Any]], primary_unit: str) -> None:
    """Render a reusable summary block for a filtered set."""
    _render_stats_card(title, summarize_catches(catches), primary_unit)


def _render_comparison_side_card(side: ComparisonSide, primary_unit: str) -> None:
    """Render one side of a Compare A vs B ComparisonSummary."""
    _render_stats_card(
        side.label,
        {
            "total": side.total,
            "mirrors": side.mirrors,
            "commons": side.commons,
            "max_grams": side.max_grams,
            "avg_grams": side.avg_grams,
            "rods": side.rods,
        },
        primary_unit,
    )


def _render_effort_overview(snapshot: AnalyticsSnapshot, primary_unit: str) -> None:
    """Render the top-level effort KPIs and interactive chart sub-tabs."""
    kpis = format_effort_kpis(snapshot.summary, primary_unit=primary_unit)
    scope_label = snapshot.lake_scope or ALL_LAKES_OPTION

    with st.container(border=True):
        st.markdown(f"**{scope_label} — Effort & Catch Overview**")
        r1_c1, r1_c2, r1_c3 = st.columns(3)
        r1_c1.metric("Total Carp", kpis["total_catches"])
        r1_c2.metric("Hours Fished", kpis["total_hours_fished"])
        r1_c3.metric("Hours / Fish", kpis["hours_per_fish"])

        r2_c1, r2_c2, r2_c3 = st.columns(3)
        r2_c1.metric("Personal Best", kpis["personal_best"])
        r2_c2.metric("Average", kpis["average_weight"])
        r2_c3.metric("Blank Rate", kpis["blank_rate_pct"])

        st.caption(f"Ratio: **{kpis['ratio']}**")
        if kpis["open_sessions_note"]:
            st.caption(kpis["open_sessions_note"])

    tab_overview, tab_swims, tab_conditions = st.tabs(
        ["Overview & Timing", "Swims & Tackle", "Conditions & Moon"]
    )

    with tab_overview:
        _render_chart(
            build_pb_progression_chart(snapshot.pb_progression, primary_unit=primary_unit),
            key="analytics_chart_pb",
        )
        _render_chart(
            build_hourly_bites_chart(snapshot.hourly_bites_uk),
            key="analytics_chart_hourly",
        )
        _render_chart(
            build_weight_distribution_chart(
                snapshot.weight_grams_list, primary_unit=primary_unit
            ),
            key="analytics_chart_weights",
        )

    with tab_swims:
        _render_chart(
            build_swim_efficiency_chart(snapshot.swim_efficiency, primary_unit=primary_unit),
            key="analytics_chart_swims",
        )
        _render_chart(
            build_category_bar_chart(
                snapshot.rod_breakdown,
                title="Rod Distribution",
                primary_unit=primary_unit,
                horizontal=False,
                color=CHART_THEME["secondary"],
            ),
            key="analytics_chart_rods",
        )
        _render_chart(
            build_category_bar_chart(
                snapshot.bait_leaderboard,
                title="Top Baits",
                primary_unit=primary_unit,
            ),
            key="analytics_chart_baits",
        )
        _render_chart(
            build_category_bar_chart(
                snapshot.rig_leaderboard,
                title="Top Rigs",
                primary_unit=primary_unit,
                color=CHART_THEME["secondary"],
            ),
            key="analytics_chart_rigs",
        )
        _render_chart(
            build_bait_rig_heatmap(snapshot.bait_rig_matrix, primary_unit=primary_unit),
            key="analytics_chart_bait_rig",
        )

    with tab_conditions:
        _render_chart(
            build_category_bar_chart(
                snapshot.pressure_trend_breakdown,
                title="Barometric Pressure Trend",
                primary_unit=primary_unit,
                horizontal=False,
                color=CHART_THEME["accent"],
            ),
            key="analytics_chart_pressure",
        )
        _render_chart(
            build_category_bar_chart(
                snapshot.wind_direction_breakdown,
                title="Wind Direction",
                primary_unit=primary_unit,
                horizontal=False,
                color=CHART_THEME["secondary"],
            ),
            key="analytics_chart_wind",
        )
        _render_chart(
            build_category_bar_chart(
                snapshot.moon_phase_breakdown,
                title="Moon Phase Breakdown",
                primary_unit=primary_unit,
                horizontal=False,
                color=CHART_THEME["primary"],
            ),
            key="analytics_chart_moon",
        )


def render_analytics_tab(
    primary_unit: str = "lb",
    db_path: Path | str | None = None,
    *,
    is_demo_mode: bool = False,
) -> None:
    """Render Tab 3: Ask Your Logbook, effort analytics, interactive charts, filters, and A vs B."""
    all_sessions = get_all_sessions(db_path=db_path)
    all_catches = query_catches(db_path=db_path)
    if not all_sessions and not all_catches:
        st.info(
            "No sessions or carp catches logged yet. Log a session in Tab 1 to unlock analytics, filters, and comparisons."
        )
        return

    # --- 0. ASK YOUR LOGBOOK (NATURAL LANGUAGE EXPLORE + INSTANT PRESETS) ---
    _render_ask_logbook_section(
        primary_unit=primary_unit,
        db_path=db_path,
        is_demo_mode=is_demo_mode,
    )

    st.divider()

    # --- 1. ANALYTICS SCOPE, EFFORT KPIS & INTERACTIVE CHARTS ---
    st.subheader("Effort Analytics & Charts")
    lakes = get_known_lakes(db_path=db_path)
    selected_scope = st.selectbox(
        "Analytics Scope",
        options=build_analytics_lake_options(lakes),
        key="analytics_lake_scope",
    )
    lake_scope = resolve_selected_lake_scope(selected_scope)
    snapshot = load_analytics_snapshot(lake_name=lake_scope, db_path=db_path)
    _render_effort_overview(snapshot, primary_unit=primary_unit)

    st.divider()

    # --- 2. COMPOUND FILTER & SIZE THRESHOLDS (> X / < Y) ---
    st.subheader("Catch Filter & Size Thresholds")
    known_baits = get_known_baits(db_path=db_path)
    known_rigs = get_known_rigs(db_path=db_path)

    f_col1, f_col2 = st.columns(2)
    with f_col1:
        f_lake = st.selectbox("Filter Lake", options=[ALL_LAKES_OPTION] + lakes, key="filter_lake")
        f_variety = st.selectbox("Carp Variety", options=["All", "Mirror", "Common"], key="filter_variety")
        f_moon = st.selectbox("Moon Phase", options=["All Phases"] + MOON_PHASES, key="filter_moon")
        f_bait = st.selectbox("Bait", options=["All Baits"] + known_baits, key="filter_bait")
    with f_col2:
        swim_pool = get_swims_for_lake(
            None if f_lake == ALL_LAKES_OPTION else f_lake, db_path=db_path
        )
        f_swim = st.selectbox("Filter Swim", options=["All Swims"] + swim_pool, key="filter_swim")
        f_rod = st.selectbox("Rod", options=["All Rods", "Left", "Middle", "Right"], key="filter_rod")
        f_rig = st.selectbox("Rig", options=["All Rigs"] + known_rigs, key="filter_rig")

    use_min = st.checkbox("Minimum weight filter (> X)", value=False, key="use_min_weight")
    min_grams: int | None = None
    if use_min:
        if primary_unit == "lb":
            m_lb, m_oz = st.columns(2)
            min_lb = m_lb.number_input("Min lb (>)", min_value=0, max_value=100, value=6, step=1, key="min_lb")
            min_oz = m_oz.number_input("Min oz (>)", min_value=0, max_value=15, value=5, step=1, key="min_oz")
            min_grams = lb_oz_to_grams(int(min_lb), int(min_oz))
        else:
            min_kg = st.number_input("Min weight > (kg)", min_value=0.0, max_value=50.0, value=3.0, step=0.1, key="min_kg")
            min_grams = kg_to_grams(float(min_kg))

    use_max = st.checkbox("Maximum weight filter (< Y)", value=False, key="use_max_weight")
    max_grams: int | None = None
    if use_max:
        if primary_unit == "lb":
            x_lb, x_oz = st.columns(2)
            max_lb = x_lb.number_input("Max lb (<)", min_value=0, max_value=100, value=20, step=1, key="max_lb")
            max_oz = x_oz.number_input("Max oz (<)", min_value=0, max_value=15, value=0, step=1, key="max_oz")
            max_grams = lb_oz_to_grams(int(max_lb), int(max_oz))
        else:
            max_kg = st.number_input("Max weight < (kg)", min_value=0.1, max_value=50.0, value=10.0, step=0.1, key="max_kg")
            max_grams = kg_to_grams(float(max_kg))

    matched = query_catches(
        lake_name=None if f_lake == ALL_LAKES_OPTION else f_lake,
        swim_name=None if f_swim == "All Swims" else f_swim,
        carp_type=None if f_variety == "All" else f_variety,
        rod=None if f_rod == "All Rods" else f_rod,
        moon_phase=None if f_moon == "All Phases" else f_moon,
        min_grams=min_grams,
        max_grams=max_grams,
        db_path=db_path,
        bait=None if f_bait == "All Baits" else f_bait,
        rig=None if f_rig == "All Rigs" else f_rig,
    )
    _render_summary_card(f"Matching Catches ({len(matched)})", matched, primary_unit)

    for c in matched:
        ts_fmt = datetime.fromisoformat(c["caught_at"]).strftime("%d %b %H:%M")
        st.markdown(
            f"- **{c['carp_type']}** • **{format_weight(c['weight_grams'], primary_unit)}** • "
            f"**{c['rod']}** @ *{c['lake_name']} — {c['swim_name']}* ({ts_fmt}, {format_moon_label(c['moon_illumination_pct'], c['moon_phase'])})"
        )
        if c.get("description") or c.get("notes"):
            st.caption(f"{c.get('description') or ''} {'• ' + c['notes'] if c.get('notes') else ''}".strip(" •"))

    st.divider()

    # --- 3. SIDE-BY-SIDE COMPARISONS (A VS B) ---
    st.subheader("Compare A vs. B")
    compare_mode = st.radio(
        "Comparison Type",
        options=["Swim X vs. Swim Y", "Moon Phase X vs. Moon Phase Y"],
        horizontal=True,
        key="compare_mode",
    )

    if compare_mode == "Swim X vs. Swim Y":
        all_swims = get_swims_for_lake(None, db_path=db_path)
        if len(all_swims) < 2:
            st.info("Log catches across at least two swims to compare Swim X vs. Swim Y.")
        else:
            a_col, b_col = st.columns(2)
            swim_a = a_col.selectbox("Swim A", options=all_swims, index=0, key="cmp_swim_a")
            swim_b = b_col.selectbox(
                "Swim B",
                options=all_swims,
                index=1 if len(all_swims) > 1 else 0,
                key="cmp_swim_b",
            )
            comparison = build_comparison_summary("swim", swim_a, swim_b, db_path=db_path)
            _render_comparison_side_card(comparison.side_a, primary_unit)
            _render_comparison_side_card(comparison.side_b, primary_unit)
    else:
        m_col1, m_col2 = st.columns(2)
        moon_a = m_col1.selectbox("Moon Phase A", options=MOON_PHASES, index=0, key="cmp_moon_a")
        moon_b = m_col2.selectbox("Moon Phase B", options=MOON_PHASES, index=4, key="cmp_moon_b")
        comparison = build_comparison_summary("moon", moon_a, moon_b, db_path=db_path)
        _render_comparison_side_card(comparison.side_a, primary_unit)
        _render_comparison_side_card(comparison.side_b, primary_unit)