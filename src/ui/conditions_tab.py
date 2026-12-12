"""Live Bankside Conditions & UK Carp Spawning Radar tab."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import streamlit as st

from src.database.db import (
    get_all_lake_locations,
    get_known_lakes,
    get_lake_location,
)
from src.ui.dev_tools_page import (
    save_lake_location_from_postcode,
    save_lake_location_manual,
)
from src.utils.conditions import (
    SLIDER_MAX_DAYS,
    SLIDER_MIN_DAYS,
    ConditionsReport,
    build_conditions_report,
    resolve_slider_datetime,
)
from src.utils.moon import format_moon_label
from src.utils.weather import UrlOpener, fetch_conditions_window

_LIKELIHOOD_BADGE = {
    "Peak": "🔥 Peak",
    "High": "🟢 High",
    "Moderate": "🟡 Moderate",
    "Low": "🔵 Low",
    "Unavailable (Offline)": "📡 Unavailable (Offline)",
}


def build_conditions_lake_options(db_path: Path | str | None = None) -> list[str]:
    """Return sorted, case-insensitively deduplicated lakes from sessions and lake_locations."""
    merged: dict[str, str] = {}
    for loc in get_all_lake_locations(db_path=db_path):
        name = str(loc["lake"]).strip()
        if name and name.casefold() not in merged:
            merged[name.casefold()] = name
    for lake in get_known_lakes(db_path=db_path):
        name = str(lake).strip()
        if name and name.casefold() not in merged:
            merged[name.casefold()] = name
    return sorted(merged.values(), key=str.casefold)


def format_slider_day_label(day_offset: int, *, now: datetime | None = None) -> str:
    """Format a -7..+7 day slider offset into a clear bankside label."""
    base_utc = (
        now.astimezone(UTC)
        if now is not None and now.tzinfo is not None
        else (now.replace(tzinfo=UTC) if now is not None else datetime.now(UTC))
    )
    target = base_utc + timedelta(days=int(day_offset))
    date_part = target.strftime("%a %d %b")
    if day_offset == 0:
        return f"Today (Now — {date_part})"
    sign = "+" if day_offset > 0 else ""
    unit = "day" if abs(day_offset) == 1 else "days"
    return f"{sign}{day_offset} {unit} ({date_part})"


def format_lunar_time_utc(iso_timestamp: str | None) -> str:
    """Format an ISO-8601 UTC moonrise/moonset string as 'HH:MM UTC', or 'None today'."""
    if not iso_timestamp:
        return "None today"
    dt = datetime.fromisoformat(iso_timestamp)
    dt_utc = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return dt_utc.strftime("%H:%M UTC")


def load_lake_conditions_report(
    lake_name: str,
    day_offset: int = 0,
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
    use_cache: bool = True,
) -> tuple[dict[str, Any] | None, ConditionsReport | None]:
    """Load saved coordinates and build a ConditionsReport (or (None, None) if unconfigured).

    Uses a single 15-minute cached 22-day Open-Meteo window so scrubbing the -7..+7 slider
    makes zero extra API calls. Gracefully degrades to offline lunar-only data if unreachable.
    """
    loc = get_lake_location(lake_name, db_path=db_path)
    if loc is None:
        return None, None

    lat = float(loc["latitude"])
    lon = float(loc["longitude"])
    target_dt = resolve_slider_datetime(day_offset, now=now)
    hourly_series = fetch_conditions_window(
        lat,
        lon,
        opener=opener,
        use_cache=use_cache,
    )
    report = build_conditions_report(target_dt, lat, lon, hourly_series=hourly_series)
    return loc, report


def _render_inline_lake_setup(
    default_lake_name: str,
    *,
    db_path: Path | str | None = None,
    expanded: bool = True,
) -> None:
    """Inline expander letting the user add approximate lake coordinates without leaving the tab."""
    title = (
        f"Add coordinates for '{default_lake_name}'"
        if default_lake_name
        else "Add coordinates for a lake"
    )
    with st.expander(title, expanded=expanded):
        st.caption(
            "Enter a UK outward code (e.g. `MK7`) or approximate latitude/longitude "
            "(automatically rounded to ~1 km for swim privacy)."
        )
        lake_val = st.text_input(
            "Lake Name",
            value=default_lake_name,
            placeholder="e.g. Pit 2",
            key=f"cond_setup_lake_{default_lake_name or 'new'}",
        )
        method = st.radio(
            "Coordinate Method",
            options=["UK Postcode / Outward Code", "Manual Lat / Lon"],
            horizontal=True,
            key=f"cond_setup_method_{default_lake_name or 'new'}",
        )
        if method == "UK Postcode / Outward Code":
            postcode_val = st.text_input(
                "UK Postcode or Outward Code",
                placeholder="e.g. MK7 or MK7 6AA",
                key=f"cond_setup_pc_{default_lake_name or 'new'}",
            )
            if st.button(
                "Lookup & Save Coordinates",
                type="primary",
                use_container_width=True,
                key=f"cond_setup_pc_btn_{default_lake_name or 'new'}",
            ):
                try:
                    saved = save_lake_location_from_postcode(
                        lake_val,
                        postcode_val,
                        db_path=db_path,
                    )
                    st.toast(
                        f"Saved '{saved['lake']}' ({saved['latitude']:.2f}, {saved['longitude']:.2f})."
                    )
                    st.rerun()
                except (ValueError, RuntimeError) as err:
                    st.error(str(err))
        else:
            c1, c2 = st.columns(2)
            with c1:
                lat_val = st.number_input(
                    "Approximate Latitude",
                    min_value=-90.0,
                    max_value=90.0,
                    value=52.04,
                    step=0.01,
                    format="%.2f",
                    key=f"cond_setup_lat_{default_lake_name or 'new'}",
                )
            with c2:
                lon_val = st.number_input(
                    "Approximate Longitude",
                    min_value=-180.0,
                    max_value=180.0,
                    value=-0.76,
                    step=0.01,
                    format="%.2f",
                    key=f"cond_setup_lon_{default_lake_name or 'new'}",
                )
            if st.button(
                "Save Coordinates",
                type="primary",
                use_container_width=True,
                key=f"cond_setup_manual_btn_{default_lake_name or 'new'}",
            ):
                try:
                    saved = save_lake_location_manual(
                        lake_val,
                        float(lat_val),
                        float(lon_val),
                        db_path=db_path,
                    )
                    st.toast(
                        f"Saved '{saved['lake']}' ({saved['latitude']:.2f}, {saved['longitude']:.2f})."
                    )
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))


def render_conditions_tab(db_path: Path | str | None = None) -> None:
    """Render Tab 4: Live Bankside Conditions & UK Carp Spawning Radar."""
    st.subheader("Bankside Conditions & Spawning Radar")

    lake_options = build_conditions_lake_options(db_path=db_path)
    if not lake_options:
        st.info("No lakes found yet. Add a lake's approximate postcode or coordinates below to check conditions.")
        _render_inline_lake_setup("", db_path=db_path, expanded=True)
        return

    selected_lake = st.selectbox(
        "Select Lake",
        options=lake_options,
        key="conditions_lake_selector",
    )

    day_offset = st.slider(
        "Time Window (Past 7 Days ↔ Next 7 Days)",
        min_value=SLIDER_MIN_DAYS,
        max_value=SLIDER_MAX_DAYS,
        value=0,
        step=1,
        help="Slide back or forward up to 7 days without extra API calls.",
        key="conditions_day_offset_slider",
    )
    st.caption(f"Showing conditions for: **{format_slider_day_label(day_offset)}**")

    loc, report = load_lake_conditions_report(
        selected_lake,
        day_offset=day_offset,
        db_path=db_path,
    )

    if loc is None or report is None:
        st.warning(
            f"No approximate coordinates saved for **{selected_lake}** yet. "
            "Add a UK postcode or lat/lon below to unlock live weather, moonrise/moonset, and spawning estimates."
        )
        _render_inline_lake_setup(selected_lake, db_path=db_path, expanded=True)
        return

    st.caption(
        f"Lake Area: `{loc['latitude']:.2f}, {loc['longitude']:.2f}` (~1 km privacy radius) • "
        f"Snapshot: `{report.target_dt_utc.strftime('%d %b %Y %H:%M UTC')}`"
    )

    if not report.weather_available:
        st.info(
            "Weather offline or timed out — showing local lunar data only.",
            icon="📡",
        )

    # --- 1. LIVE / FORECAST BANKSIDE WEATHER ---
    w1, w2, w3 = st.columns(3)
    with w1:
        if report.air_pressure_hpa is not None:
            w1.metric(
                "Barometric Pressure",
                f"{report.air_pressure_hpa:.1f} hPa",
                delta=report.pressure_trend or "Steady",
                delta_color="off",
            )
        else:
            w1.metric("Barometric Pressure", "—", delta="Offline", delta_color="off")
    with w2:
        if report.wind_speed_mph is not None and report.wind_direction:
            w2.metric("Wind", f"{report.wind_direction} {report.wind_speed_mph:.1f} mph")
        elif report.wind_speed_mph is not None:
            w2.metric("Wind", f"{report.wind_speed_mph:.1f} mph")
        else:
            w2.metric("Wind", "—")
    with w3:
        if report.temperature_c is not None:
            w3.metric("Air Temp", f"{report.temperature_c:.1f} °C")
        else:
            w3.metric("Air Temp", "—")

    # --- 2. ASTRONOMICAL / LUNAR DETAILS (ALWAYS AVAILABLE OFFLINE) ---
    m1, m2, m3 = st.columns(3)
    with m1:
        m1.metric("Moon Phase", format_moon_label(report.moon_illumination_pct, report.moon_phase))
    with m2:
        m2.metric("Moonrise", format_lunar_time_utc(report.moonrise_at))
    with m3:
        m3.metric("Moonset", format_lunar_time_utc(report.moonset_at))

    st.divider()

    # --- 3. CARP SPAWNING LIKELIHOOD ESTIMATE ---
    spawning = report.spawning
    badge = _LIKELIHOOD_BADGE.get(spawning.likelihood, spawning.likelihood)

    with st.container(border=True):
        st.markdown("### Carp Spawning Likelihood *(Estimate)*")
        s1, s2 = st.columns(2)
        with s1:
            score_suffix = f" ({spawning.score}/100)" if spawning.score is not None else ""
            s1.metric("Likelihood", f"{badge}{score_suffix}")
        with s2:
            proxy_str = (
                f"{spawning.rolling_5d_temp_c:.1f} °C"
                if spawning.rolling_5d_temp_c is not None
                else "—"
            )
            s2.metric("5-Day Mean Air Temp", proxy_str)

        for factor in spawning.factors:
            st.markdown(f"- {factor}")
        st.caption(f"ℹ️ {spawning.disclaimer}")