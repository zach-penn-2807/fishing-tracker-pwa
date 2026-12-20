"""Pure headless Plotly chart builders consuming src/utils/analytics.py payloads.

Zero Streamlit or database imports — restyle CHART_THEME in one place for Phase 5 UI updates.
"""

from __future__ import annotations

from collections.abc import Sequence

import plotly.graph_objects as go

from src.utils.analytics import (
    BaitRigCell,
    CategoryStat,
    HourlyBiteBucket,
    PBPoint,
)
from src.utils.formatting import (
    GRAMS_PER_OZ,
    OZ_PER_LB,
    format_weight,
    grams_to_kg,
    normalize_weight_unit,
)

CHART_THEME: dict[str, str] = {
    "primary": "#1B7F5C",
    "secondary": "#2E6F95",
    "accent": "#D97706",
    "muted": "#94A3B8",
    "text": "#111A16",
    "grid": "#E2E8F0",
    "paper_bg": "rgba(0,0,0,0)",
    "plot_bg": "rgba(0,0,0,0)",
}

_GRAMS_PER_LB = GRAMS_PER_OZ * OZ_PER_LB


def _grams_to_plot_value(grams: int, primary_unit: str) -> float:
    unit = normalize_weight_unit(primary_unit)
    if unit == "kg":
        return grams_to_kg(grams)
    return round(grams / _GRAMS_PER_LB, 2)


def _unit_axis_label(primary_unit: str) -> str:
    return "Weight (kg)" if normalize_weight_unit(primary_unit) == "kg" else "Weight (lb)"


def _apply_mobile_layout(
    fig: go.Figure,
    *,
    title: str,
    height: int = 320,
    x_title: str | None = None,
    y_title: str | None = None,
    show_legend: bool = False,
) -> go.Figure:
    """Apply consistent, touch-scroll-safe layout defaults for mobile Safari and desktop."""
    fig.update_layout(
        title={"text": title, "x": 0.0, "xanchor": "left", "font": {"size": 15}},
        height=height,
        margin={"l": 12, "r": 12, "t": 44, "b": 36},
        paper_bgcolor=CHART_THEME["paper_bg"],
        plot_bgcolor=CHART_THEME["plot_bg"],
        font={"color": CHART_THEME["text"], "size": 12},
        showlegend=show_legend,
        dragmode=False,
        hovermode="closest",
        xaxis={
            "title": x_title,
            "gridcolor": CHART_THEME["grid"],
            "zeroline": False,
        },
        yaxis={
            "title": y_title,
            "gridcolor": CHART_THEME["grid"],
            "zeroline": False,
        },
    )
    return fig


def _empty_figure(title: str, message: str, *, height: int = 240) -> go.Figure:
    """Return a clean placeholder figure when a chart has no matching data."""
    fig = go.Figure()
    fig.add_annotation(
        text=message,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
        font={"size": 13, "color": CHART_THEME["muted"]},
    )
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _apply_mobile_layout(fig, title=title, height=height)


def build_pb_progression_chart(
    pb_points: Sequence[PBPoint],
    primary_unit: str = "lb",
) -> go.Figure:
    """Build a chronological Personal Best progression line chart."""
    title = "Personal Best Progression"
    if not pb_points:
        return _empty_figure(title, "Log catches to track your Personal Best progression.")

    unit = normalize_weight_unit(primary_unit)
    x_vals = [point.caught_at for point in pb_points]
    y_vals = [_grams_to_plot_value(point.weight_grams, unit) for point in pb_points]
    hover_texts = [
        (
            f"<b>{format_weight(point.weight_grams, unit, show_secondary=False)}</b> "
            f"({point.carp_type})<br>{point.lake_name} — {point.swim_name}<br>{point.caught_at[:10]}"
        )
        for point in pb_points
    ]

    fig = go.Figure(
        data=[
            go.Scatter(
                x=x_vals,
                y=y_vals,
                mode="lines+markers",
                line={"color": CHART_THEME["primary"], "width": 3, "shape": "hv"},
                marker={"size": 9, "color": CHART_THEME["accent"]},
                text=hover_texts,
                hovertemplate="%{text}<extra></extra>",
                name="PB",
            )
        ]
    )
    return _apply_mobile_layout(
        fig,
        title=title,
        y_title=_unit_axis_label(unit),
        x_title="Date",
    )


def build_hourly_bites_chart(
    hourly_bites: Sequence[HourlyBiteBucket],
) -> go.Figure:
    """Build a 24-hour UK local-time bite distribution bar chart."""
    title = "24-Hour Bite Window (UK Local Time)"
    if not hourly_bites or all(b.catches == 0 for b in hourly_bites):
        return _empty_figure(title, "No timestamped catches available for bite-window analysis.")

    labels = [f"{b.hour:02d}:00" for b in hourly_bites]
    counts = [b.catches for b in hourly_bites]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=counts,
                marker_color=CHART_THEME["primary"],
                hovertemplate="<b>%{x}</b><br>Catches: %{y}<extra></extra>",
                name="Catches",
            )
        ]
    )
    fig.update_xaxes(tickangle=-45, dtick=2)
    return _apply_mobile_layout(fig, title=title, x_title="Hour (UK)", y_title="Catches")


def build_weight_distribution_chart(
    weight_grams_list: Sequence[int],
    primary_unit: str = "lb",
) -> go.Figure:
    """Build a catch weight distribution histogram in the active display unit."""
    title = "Weight Distribution"
    if not weight_grams_list:
        return _empty_figure(title, "No catch weights logged yet.")

    unit = normalize_weight_unit(primary_unit)
    values = [_grams_to_plot_value(grams, unit) for grams in weight_grams_list]
    unit_suffix = "kg" if unit == "kg" else "lb"

    fig = go.Figure(
        data=[
            go.Histogram(
                x=values,
                marker_color=CHART_THEME["secondary"],
                hovertemplate=f"Range: %{{x}} {unit_suffix}<br>Catches: %{{y}}<extra></extra>",
                name="Weights",
            )
        ]
    )
    return _apply_mobile_layout(
        fig,
        title=title,
        x_title=_unit_axis_label(unit),
        y_title="Catches",
    )


def build_swim_efficiency_chart(
    swim_stats: Sequence[CategoryStat],
    primary_unit: str = "lb",
    *,
    max_items: int = 12,
) -> go.Figure:
    """Build a horizontal swim comparison chart showing catches and closed-stint effort hover details."""
    title = "Swim Efficiency (Catches & Effort)"
    if not swim_stats:
        return _empty_figure(title, "No swims recorded in this scope yet.")

    unit = normalize_weight_unit(primary_unit)
    trimmed = list(swim_stats[:max_items])[::-1]

    labels = [s.label for s in trimmed]
    catches = [s.catches for s in trimmed]
    hover_texts = []
    for stat in trimmed:
        pb_str = (
            format_weight(stat.max_grams, unit, show_secondary=False)
            if stat.max_grams
            else "—"
        )
        hours_str = f"{stat.hours_fished:.1f}h" if stat.hours_fished is not None else "—"
        hpf_str = f"{stat.hours_per_fish:.1f} h/fish" if stat.hours_per_fish is not None else "—"
        hover_texts.append(
            f"<b>{stat.label}</b><br>"
            f"Catches: {stat.catches} ({stat.mirrors}M / {stat.commons}C)<br>"
            f"Closed Hours: {hours_str}<br>"
            f"Effort Rate: {hpf_str}<br>"
            f"PB: {pb_str}"
        )

    bar_labels = [
        f"{s.catches} ({s.hours_per_fish:.1f}h/f)" if s.hours_per_fish is not None else str(s.catches)
        for s in trimmed
    ]

    fig = go.Figure(
        data=[
            go.Bar(
                x=catches,
                y=labels,
                orientation="h",
                marker_color=CHART_THEME["primary"],
                text=bar_labels,
                textposition="auto",
                customdata=hover_texts,
                hovertemplate="%{customdata}<extra></extra>",
                name="Swims",
            )
        ]
    )
    height = max(280, min(520, 90 + (34 * len(trimmed))))
    return _apply_mobile_layout(fig, title=title, height=height, x_title="Catches")


def build_category_bar_chart(
    stats: Sequence[CategoryStat],
    *,
    title: str,
    primary_unit: str = "lb",
    max_items: int = 12,
    horizontal: bool = True,
    color: str | None = None,
) -> go.Figure:
    """Reusable bar chart builder for rods, baits, rigs, pressure trends, wind, and moon phases."""
    if not stats or all(s.catches == 0 for s in stats):
        return _empty_figure(title, "No catches recorded for this breakdown yet.")

    unit = normalize_weight_unit(primary_unit)
    selected = list(stats[:max_items])
    ordered = selected[::-1] if horizontal else selected

    labels = [s.label for s in ordered]
    counts = [s.catches for s in ordered]
    hover_texts = []
    for stat in ordered:
        pb_str = (
            format_weight(stat.max_grams, unit, show_secondary=False)
            if stat.max_grams
            else "—"
        )
        avg_str = (
            format_weight(stat.avg_grams, unit, show_secondary=False)
            if stat.avg_grams
            else "—"
        )
        hover_texts.append(
            f"<b>{stat.label}</b><br>"
            f"Catches: {stat.catches} ({stat.mirrors}M / {stat.commons}C)<br>"
            f"PB: {pb_str} • Avg: {avg_str}"
        )

    bar_color = color or CHART_THEME["primary"]
    if horizontal:
        trace = go.Bar(
            x=counts,
            y=labels,
            orientation="h",
            marker_color=bar_color,
            customdata=hover_texts,
            hovertemplate="%{customdata}<extra></extra>",
        )
        height = max(260, min(500, 90 + (32 * len(ordered))))
        return _apply_mobile_layout(go.Figure(data=[trace]), title=title, height=height, x_title="Catches")

    trace = go.Bar(
        x=labels,
        y=counts,
        marker_color=bar_color,
        customdata=hover_texts,
        hovertemplate="%{customdata}<extra></extra>",
    )
    fig = go.Figure(data=[trace])
    if len(labels) > 6:
        fig.update_xaxes(tickangle=-35)
    return _apply_mobile_layout(fig, title=title, y_title="Catches")


def build_bait_rig_heatmap(
    cells: Sequence[BaitRigCell],
    primary_unit: str = "lb",
    *,
    max_baits: int = 10,
    max_rigs: int = 10,
) -> go.Figure:
    """Build a Bait x Rig performance heatmap for catches recording both fields."""
    title = "Bait × Rig Performance Matrix"
    if not cells:
        return _empty_figure(title, "Log catches with both Bait and Rig to unlock this matrix.")

    unit = normalize_weight_unit(primary_unit)
    bait_totals: dict[str, int] = {}
    rig_totals: dict[str, int] = {}
    cell_map: dict[tuple[str, str], BaitRigCell] = {}

    for cell in cells:
        bait_totals[cell.bait] = bait_totals.get(cell.bait, 0) + cell.catches
        rig_totals[cell.rig] = rig_totals.get(cell.rig, 0) + cell.catches
        cell_map[(cell.bait, cell.rig)] = cell

    top_baits = [
        b for b, _ in sorted(bait_totals.items(), key=lambda kv: (-kv[1], kv[0].casefold()))[:max_baits]
    ]
    top_rigs = [
        r for r, _ in sorted(rig_totals.items(), key=lambda kv: (-kv[1], kv[0].casefold()))[:max_rigs]
    ]

    z_rows: list[list[int]] = []
    text_rows: list[list[str]] = []
    hover_rows: list[list[str]] = []

    for bait in top_baits:
        z_row: list[int] = []
        text_row: list[str] = []
        hover_row: list[str] = []
        for rig in top_rigs:
            cell = cell_map.get((bait, rig))
            if cell is None:
                z_row.append(0)
                text_row.append("")
                hover_row.append(f"<b>{bait} + {rig}</b><br>Catches: 0")
            else:
                pb_str = format_weight(cell.max_grams, unit, show_secondary=False) if cell.max_grams else "—"
                avg_str = format_weight(cell.avg_grams, unit, show_secondary=False) if cell.avg_grams else "—"
                z_row.append(cell.catches)
                text_row.append(str(cell.catches))
                hover_row.append(
                    f"<b>{bait} + {rig}</b><br>Catches: {cell.catches}<br>PB: {pb_str} • Avg: {avg_str}"
                )
        z_rows.append(z_row)
        text_rows.append(text_row)
        hover_rows.append(hover_row)

    fig = go.Figure(
        data=[
            go.Heatmap(
                z=z_rows,
                x=top_rigs,
                y=top_baits,
                text=text_rows,
                texttemplate="%{text}",
                customdata=hover_rows,
                hovertemplate="%{customdata}<extra></extra>",
                colorscale="Greens",
                showscale=False,
            )
        ]
    )
    height = max(280, min(520, 110 + (36 * len(top_baits))))
    return _apply_mobile_layout(fig, title=title, height=height, x_title="Rig", y_title="Bait")