"""Pure headless angling analytics and effort calculation engine (zero UI/chart imports)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from src.utils.moon import MOON_PHASES
from src.utils.weather import CARDINAL_DIRECTIONS

UK_TIMEZONE = ZoneInfo("Europe/London")
RODS: tuple[str, ...] = ("Left", "Middle", "Right")
PRESSURE_TRENDS: tuple[str, ...] = ("Rising", "Falling", "Steady")
UNSPECIFIED_LABEL = "Unspecified"

_PRESSURE_TREND_CANONICAL: dict[str, str] = {t.casefold(): t for t in PRESSURE_TRENDS}
_CARDINAL_CANONICAL: dict[str, str] = {d.casefold(): d for d in CARDINAL_DIRECTIONS}


@dataclass(frozen=True)
class EffortSummary:
    """Closed-interval effort KPIs paired with overall catch and weight totals."""

    total_catches: int
    mirror_count: int
    common_count: int
    personal_best_grams: int
    average_weight_grams: int
    total_sessions: int
    closed_sessions: int
    open_sessions_excluded: int
    blank_sessions: int
    blank_rate_pct: float | None
    total_hours_fished: float
    closed_session_catches: int
    hours_per_fish: float | None


@dataclass(frozen=True)
class CategoryStat:
    """Reusable breakdown row for swims, rods, baits, rigs, weather, and moon phases."""

    label: str
    catches: int
    mirrors: int
    commons: int
    max_grams: int
    avg_grams: int
    hours_fished: float | None = None
    hours_per_fish: float | None = None


@dataclass(frozen=True)
class PBPoint:
    """Single chronological Personal Best milestone."""

    caught_at: str
    weight_grams: int
    carp_type: str
    lake_name: str
    swim_name: str


@dataclass(frozen=True)
class HourlyBiteBucket:
    """Catch count for one UK local hour-of-day bucket (0-23)."""

    hour: int
    catches: int


@dataclass(frozen=True)
class BaitRigCell:
    """Aggregated performance for one named (bait, rig) tackle pairing."""

    bait: str
    rig: str
    catches: int
    max_grams: int
    avg_grams: int


@dataclass(frozen=True)
class AnalyticsSnapshot:
    """Complete UI-agnostic analytics payload for Explore, charts, and future NLQ."""

    lake_scope: str | None
    summary: EffortSummary
    pb_progression: tuple[PBPoint, ...]
    hourly_bites_uk: tuple[HourlyBiteBucket, ...]
    weight_grams_list: tuple[int, ...]
    swim_efficiency: tuple[CategoryStat, ...]
    rod_breakdown: tuple[CategoryStat, ...]
    bait_leaderboard: tuple[CategoryStat, ...]
    rig_leaderboard: tuple[CategoryStat, ...]
    bait_rig_matrix: tuple[BaitRigCell, ...]
    pressure_trend_breakdown: tuple[CategoryStat, ...]
    wind_direction_breakdown: tuple[CategoryStat, ...]
    moon_phase_breakdown: tuple[CategoryStat, ...]


def _parse_utc_datetime(value: str | datetime | None) -> datetime | None:
    """Parse an ISO-8601 string or datetime into timezone-aware UTC, returning None if invalid."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            dt = datetime.fromisoformat(cleaned)
        except ValueError:
            return None
    else:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def duration_hours(start_iso: str | None, end_iso: str | None) -> float | None:
    """Return elapsed hours for a completed interval, or None if open/invalid (Option B)."""
    start_dt = _parse_utc_datetime(start_iso)
    end_dt = _parse_utc_datetime(end_iso)
    if start_dt is None or end_dt is None:
        return None
    return max(0.0, (end_dt - start_dt).total_seconds() / 3600.0)


def uk_local_hour(caught_at_iso: str | None) -> int | None:
    """Convert an ISO-8601 catch timestamp to UK local hour (0-23, GMT/BST aware)."""
    dt_utc = _parse_utc_datetime(caught_at_iso)
    if dt_utc is None:
        return None
    return dt_utc.astimezone(UK_TIMEZONE).hour


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _chronological_catches(catches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order catches oldest-first so first-logged casing matches db.get_known_baits()/rigs()."""
    min_dt = datetime.min.replace(tzinfo=UTC)
    return sorted(
        catches,
        key=lambda c: (
            _parse_utc_datetime(c.get("caught_at")) or min_dt,
            int(c.get("id") or 0),
        ),
    )


def _normalize_pressure_trend(value: Any) -> str:
    cleaned = _clean_text(value)
    if cleaned is None:
        return UNSPECIFIED_LABEL
    return _PRESSURE_TREND_CANONICAL.get(cleaned.casefold(), UNSPECIFIED_LABEL)


def _normalize_wind_direction(value: Any) -> str:
    cleaned = _clean_text(value)
    if cleaned is None:
        return UNSPECIFIED_LABEL
    return _CARDINAL_CANONICAL.get(cleaned.casefold(), UNSPECIFIED_LABEL)


def _build_category_stat(
    label: str,
    catches: list[dict[str, Any]],
    *,
    hours_fished: float | None = None,
    closed_catch_count: int | None = None,
) -> CategoryStat:
    total = len(catches)
    mirrors = sum(1 for c in catches if c.get("carp_type") == "Mirror")
    commons = sum(1 for c in catches if c.get("carp_type") == "Common")
    weights = [int(c["weight_grams"]) for c in catches if c.get("weight_grams")]
    max_grams = max(weights, default=0)
    avg_grams = int(round(sum(weights) / len(weights))) if weights else 0

    rounded_hours: float | None = None
    hpf: float | None = None
    if hours_fished is not None:
        rounded_hours = round(hours_fished, 2)
        effort_catches = total if closed_catch_count is None else closed_catch_count
        if rounded_hours > 0 and effort_catches > 0:
            hpf = round(rounded_hours / effort_catches, 2)

    return CategoryStat(
        label=label,
        catches=total,
        mirrors=mirrors,
        commons=commons,
        max_grams=max_grams,
        avg_grams=avg_grams,
        hours_fished=rounded_hours,
        hours_per_fish=hpf,
    )


def compute_effort_summary(
    sessions: list[dict[str, Any]],
    catches: list[dict[str, Any]],
) -> EffortSummary:
    """Compute overall catch stats plus completed-session effort KPIs (Option B)."""
    total_catches = len(catches)
    mirrors = sum(1 for c in catches if c.get("carp_type") == "Mirror")
    commons = sum(1 for c in catches if c.get("carp_type") == "Common")
    weights = [int(c["weight_grams"]) for c in catches if c.get("weight_grams")]

    catches_by_session: dict[int, int] = defaultdict(int)
    for catch in catches:
        sid = catch.get("session_id")
        if sid is not None:
            catches_by_session[int(sid)] += 1

    closed_hours = 0.0
    closed_sessions = 0
    open_sessions = 0
    blank_sessions = 0
    closed_session_catches = 0

    for session in sessions:
        hours = duration_hours(session.get("start_time"), session.get("end_time"))
        if hours is None:
            open_sessions += 1
            continue
        closed_sessions += 1
        closed_hours += hours
        sid = int(session["id"])
        session_catches = catches_by_session.get(sid, 0)
        closed_session_catches += session_catches
        if session_catches == 0:
            blank_sessions += 1

    total_hours_rounded = round(closed_hours, 2)
    blank_rate = round((blank_sessions / closed_sessions) * 100.0, 1) if closed_sessions else None
    hours_per_fish = (
        round(total_hours_rounded / closed_session_catches, 2)
        if total_hours_rounded > 0 and closed_session_catches > 0
        else None
    )

    return EffortSummary(
        total_catches=total_catches,
        mirror_count=mirrors,
        common_count=commons,
        personal_best_grams=max(weights, default=0),
        average_weight_grams=int(round(sum(weights) / len(weights))) if weights else 0,
        total_sessions=len(sessions),
        closed_sessions=closed_sessions,
        open_sessions_excluded=open_sessions,
        blank_sessions=blank_sessions,
        blank_rate_pct=blank_rate,
        total_hours_fished=total_hours_rounded,
        closed_session_catches=closed_session_catches,
        hours_per_fish=hours_per_fish,
    )


def compute_pb_progression(catches: list[dict[str, Any]]) -> tuple[PBPoint, ...]:
    """Return chronological Personal Best milestones across the catch list."""
    sortable: list[tuple[datetime, int, dict[str, Any]]] = []
    for idx, catch in enumerate(catches):
        dt_utc = _parse_utc_datetime(catch.get("caught_at"))
        if dt_utc is None or not catch.get("weight_grams"):
            continue
        sortable.append((dt_utc, int(catch.get("id") or idx), catch))

    sortable.sort(key=lambda item: (item[0], item[1]))

    points: list[PBPoint] = []
    best_grams = 0
    for _, _, catch in sortable:
        weight = int(catch["weight_grams"])
        if weight > best_grams:
            best_grams = weight
            points.append(
                PBPoint(
                    caught_at=str(catch["caught_at"]),
                    weight_grams=weight,
                    carp_type=str(catch.get("carp_type") or ""),
                    lake_name=str(catch.get("lake_name") or ""),
                    swim_name=str(catch.get("swim_name") or ""),
                )
            )
    return tuple(points)


def compute_hourly_bites_uk(catches: list[dict[str, Any]]) -> tuple[HourlyBiteBucket, ...]:
    """Bucket catch counts into 24 UK local-time hours (0-23)."""
    counts = [0] * 24
    for catch in catches:
        hour = uk_local_hour(catch.get("caught_at"))
        if hour is not None:
            counts[hour] += 1
    return tuple(HourlyBiteBucket(hour=h, catches=counts[h]) for h in range(24))


def compute_swim_efficiency(
    sessions: list[dict[str, Any]],
    swim_stints: list[dict[str, Any]],
    catches: list[dict[str, Any]],
) -> tuple[CategoryStat, ...]:
    """Compute per-swim catch totals, closed-stint hours fished, and hours-per-fish."""
    closed_session_ids = {
        int(s["id"])
        for s in sessions
        if duration_hours(s.get("start_time"), s.get("end_time")) is not None
    }

    swim_hours: dict[str, float] = defaultdict(float)
    closed_stint_ids: set[int] = set()
    known_swims: set[str] = set()

    for stint in swim_stints:
        swim = _clean_text(stint.get("swim_name"))
        if swim is None:
            continue
        known_swims.add(swim)
        hours = duration_hours(stint.get("started_at"), stint.get("ended_at"))
        if hours is not None:
            swim_hours[swim] += hours
            if stint.get("id") is not None:
                closed_stint_ids.add(int(stint["id"]))

    catches_by_swim: dict[str, list[dict[str, Any]]] = defaultdict(list)
    closed_counts_by_swim: dict[str, int] = defaultdict(int)
    for catch in catches:
        swim = _clean_text(catch.get("swim_name")) or UNSPECIFIED_LABEL
        known_swims.add(swim)
        catches_by_swim[swim].append(catch)
        stint_id = catch.get("swim_stint_id")
        session_id = catch.get("session_id")
        in_closed_stint = (
            (stint_id is not None and int(stint_id) in closed_stint_ids)
            or (stint_id is None and session_id is not None and int(session_id) in closed_session_ids)
        )
        if in_closed_stint:
            closed_counts_by_swim[swim] += 1

    stats = [
        _build_category_stat(
            swim,
            catches_by_swim.get(swim, []),
            hours_fished=swim_hours.get(swim, 0.0),
            closed_catch_count=closed_counts_by_swim.get(swim, 0),
        )
        for swim in known_swims
    ]
    stats.sort(key=lambda s: (-s.catches, -(s.hours_fished or 0.0), s.label.casefold()))
    return tuple(stats)


def _compute_ordered_breakdown(
    catches: list[dict[str, Any]],
    key_fn: Any,
    ordered_labels: tuple[str, ...] | list[str],
    *,
    include_zero_ordered: bool = True,
) -> tuple[CategoryStat, ...]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for catch in catches:
        grouped[key_fn(catch)].append(catch)

    results: list[CategoryStat] = []
    seen: set[str] = set()
    for label in ordered_labels:
        if include_zero_ordered or label in grouped:
            results.append(_build_category_stat(label, grouped.get(label, [])))
            seen.add(label)

    extras = sorted(
        (lbl for lbl in grouped if lbl not in seen),
        key=lambda lbl: (lbl == UNSPECIFIED_LABEL, lbl.casefold()),
    )
    for label in extras:
        results.append(_build_category_stat(label, grouped[label]))
    return tuple(results)


def _compute_tackle_leaderboard(
    catches: list[dict[str, Any]],
    field: str,
) -> tuple[CategoryStat, ...]:
    canonical_name: dict[str, str] = {}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for catch in _chronological_catches(catches):
        cleaned = _clean_text(catch.get(field))
        if cleaned is None:
            grouped[UNSPECIFIED_LABEL].append(catch)
            continue
        key = cleaned.casefold()
        label = canonical_name.setdefault(key, cleaned)
        grouped[label].append(catch)

    stats = [_build_category_stat(label, items) for label, items in grouped.items()]
    stats.sort(
        key=lambda s: (
            s.label == UNSPECIFIED_LABEL,
            -s.catches,
            -s.max_grams,
            s.label.casefold(),
        )
    )
    return tuple(stats)


def compute_bait_rig_matrix(catches: list[dict[str, Any]]) -> tuple[BaitRigCell, ...]:
    """Aggregate catches that specify both bait and rig for a Bait x Rig performance matrix."""
    bait_names: dict[str, str] = {}
    rig_names: dict[str, str] = {}
    grouped: dict[tuple[str, str], list[int]] = defaultdict(list)

    for catch in _chronological_catches(catches):
        bait = _clean_text(catch.get("bait"))
        rig = _clean_text(catch.get("rig"))
        if bait is None or rig is None:
            continue
        b_label = bait_names.setdefault(bait.casefold(), bait)
        r_label = rig_names.setdefault(rig.casefold(), rig)
        weight = int(catch["weight_grams"]) if catch.get("weight_grams") else 0
        grouped[(b_label, r_label)].append(weight)

    cells = [
        BaitRigCell(
            bait=bait,
            rig=rig,
            catches=len(weights),
            max_grams=max(weights, default=0),
            avg_grams=int(round(sum(weights) / len(weights))) if weights else 0,
        )
        for (bait, rig), weights in grouped.items()
    ]
    cells.sort(key=lambda c: (-c.catches, -c.max_grams, c.bait.casefold(), c.rig.casefold()))
    return tuple(cells)


def build_analytics_snapshot(
    sessions: list[dict[str, Any]],
    swim_stints: list[dict[str, Any]],
    catches: list[dict[str, Any]],
    *,
    lake_name: str | None = None,
) -> AnalyticsSnapshot:
    """Build a complete, UI-agnostic AnalyticsSnapshot (optionally scoped to one lake)."""
    scope = _clean_text(lake_name)
    if scope is not None:
        scope_key = scope.casefold()
        scoped_sessions = [
            s for s in sessions if (_clean_text(s.get("lake_name")) or "").casefold() == scope_key
        ]
        scoped_session_ids = {int(s["id"]) for s in scoped_sessions if s.get("id") is not None}
        scoped_stints = [
            st
            for st in swim_stints
            if (_clean_text(st.get("lake_name")) or "").casefold() == scope_key
            or (st.get("session_id") is not None and int(st["session_id"]) in scoped_session_ids)
        ]
        scoped_catches = [
            c for c in catches if (_clean_text(c.get("lake_name")) or "").casefold() == scope_key
        ]
    else:
        scoped_sessions = list(sessions)
        scoped_stints = list(swim_stints)
        scoped_catches = list(catches)

    return AnalyticsSnapshot(
        lake_scope=scope,
        summary=compute_effort_summary(scoped_sessions, scoped_catches),
        pb_progression=compute_pb_progression(scoped_catches),
        hourly_bites_uk=compute_hourly_bites_uk(scoped_catches),
        weight_grams_list=tuple(
            int(c["weight_grams"]) for c in scoped_catches if c.get("weight_grams")
        ),
        swim_efficiency=compute_swim_efficiency(scoped_sessions, scoped_stints, scoped_catches),
        rod_breakdown=_compute_ordered_breakdown(
            scoped_catches,
            lambda c: _clean_text(c.get("rod")) or UNSPECIFIED_LABEL,
            RODS,
            include_zero_ordered=True,
        ),
        bait_leaderboard=_compute_tackle_leaderboard(scoped_catches, "bait"),
        rig_leaderboard=_compute_tackle_leaderboard(scoped_catches, "rig"),
        bait_rig_matrix=compute_bait_rig_matrix(scoped_catches),
        pressure_trend_breakdown=_compute_ordered_breakdown(
            scoped_catches,
            lambda c: _normalize_pressure_trend(c.get("pressure_trend")),
            PRESSURE_TRENDS,
            include_zero_ordered=True,
        ),
        wind_direction_breakdown=_compute_ordered_breakdown(
            scoped_catches,
            lambda c: _normalize_wind_direction(c.get("wind_direction")),
            CARDINAL_DIRECTIONS,
            include_zero_ordered=True,
        ),
        moon_phase_breakdown=_compute_ordered_breakdown(
            scoped_catches,
            lambda c: _clean_text(c.get("moon_phase")) or UNSPECIFIED_LABEL,
            MOON_PHASES,
            include_zero_ordered=True,
        ),
    )