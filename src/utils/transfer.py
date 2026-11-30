from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from src.utils.moon import calculate_moon_details

VALID_CARP_TYPES = {"Mirror", "Common"}
VALID_RODS = {"Left", "Middle", "Right"}


@dataclass
class AnomalyFlag:
    level: str  # "warning" | "error"
    entity_type: str  # "session" | "stint" | "catch"
    ref_id: str
    field_name: str
    message: str


@dataclass
class PreparedBundle:
    format_version: str
    source: str
    sessions: list[dict[str, Any]] = field(default_factory=list)
    anomalies: list[AnomalyFlag] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    moon_backfilled_count: int = 0


def parse_iso_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def make_catch_match_key(catch: dict[str, Any]) -> tuple[str, int, str, str]:
    caught_at = str(catch.get("caught_at", "")).strip()
    weight_grams = int(catch.get("weight_grams", 0))
    carp_type = str(catch.get("carp_type", "")).strip()
    rod = str(catch.get("rod", "")).strip()
    return (caught_at, weight_grams, carp_type, rod)


def _needs_moon_backfill(catch: dict[str, Any]) -> bool:
    phase = str(catch.get("moon_phase") or "").strip()
    illum = catch.get("moon_illumination_pct")
    try:
        illum_val = float(illum) if illum is not None else 0.0
    except (TypeError, ValueError):
        illum_val = 0.0
    return phase in {"", "Unknown"} or illum_val <= 0.0


def _compute_moon(dt: datetime) -> tuple[float, str]:
    """Compute (moon_illumination_pct, moon_phase) via src.utils.moon.calculate_moon_details."""
    res = calculate_moon_details(dt)
    if isinstance(res, dict):
        pct = float(
            res.get("moon_illumination_pct")
            if res.get("moon_illumination_pct") is not None
            else res.get("illumination_pct", res.get("illumination", 0.0))
        )
        phase = str(res.get("moon_phase") or res.get("phase") or res.get("phase_name") or "Unknown")
        return pct, phase
    if isinstance(res, (tuple, list)) and len(res) >= 2:
        first, second = res[0], res[1]
        if isinstance(first, (int, float)) and isinstance(second, str):
            return float(first), second
        if isinstance(first, str) and isinstance(second, (int, float)):
            return float(second), first
    raise ValueError(f"Unexpected return format from calculate_moon_details: {res!r}")


def prepare_import_bundle(payload: Any) -> PreparedBundle:
    """Validate a v2.0 JSON bundle, backfill unknown/0.0 moon data, and flag anomalies."""
    result = PreparedBundle(
        format_version=str(payload.get("format_version", "")) if isinstance(payload, dict) else "",
        source=str(payload.get("source", "uploaded_json")) if isinstance(payload, dict) else "uploaded_json",
    )

    if not isinstance(payload, dict):
        result.errors.append("Root JSON must be an object.")
        return result

    if result.format_version != "2.0":
        result.errors.append(f"Unsupported format_version '{result.format_version}'. Expected '2.0'.")
        return result

    raw_sessions = payload.get("sessions")
    if not isinstance(raw_sessions, list):
        result.errors.append("Bundle is missing a 'sessions' list.")
        return result

    for s_idx, raw_sess in enumerate(raw_sessions):
        if not isinstance(raw_sess, dict):
            result.errors.append(f"Session at index {s_idx} is not an object.")
            continue

        temp_sid = str(raw_sess.get("temp_session_id") or f"sess_{s_idx + 1:03d}")
        lake_name = str(raw_sess.get("lake_name") or "").strip()
        start_str = str(raw_sess.get("start_time") or "").strip()
        end_raw = raw_sess.get("end_time")
        end_str = str(end_raw).strip() if end_raw not in (None, "") else None
        notes = str(raw_sess.get("notes") or "")

        start_dt = parse_iso_timestamp(start_str)
        end_dt = parse_iso_timestamp(end_str) if end_str else None

        if not lake_name:
            result.errors.append(f"{temp_sid}: missing required 'lake_name'.")
        if start_dt is None:
            result.errors.append(f"{temp_sid}: invalid or missing 'start_time' ({start_str!r}).")
        if end_str is not None and end_dt is None:
            result.errors.append(f"{temp_sid}: invalid 'end_time' ({end_str!r}).")

        if start_dt and end_dt and end_dt < start_dt:
            result.anomalies.append(
                AnomalyFlag(
                    level="warning",
                    entity_type="session",
                    ref_id=temp_sid,
                    field_name="end_time",
                    message=f"{temp_sid}: end_time ({end_str}) is earlier than start_time ({start_str}).",
                )
            )
        elif start_dt and end_dt and (end_dt - start_dt).total_seconds() < 3600:
            result.anomalies.append(
                AnomalyFlag(
                    level="warning",
                    entity_type="session",
                    ref_id=temp_sid,
                    field_name="end_time",
                    message=f"{temp_sid}: very short session window ({start_str} to {end_str}).",
                )
            )

        stints_by_temp_id: dict[str, dict[str, Any]] = {}
        prepared_stints: list[dict[str, Any]] = []
        raw_stints = raw_sess.get("swim_stints") or []

        if not isinstance(raw_stints, list):
            result.errors.append(f"{temp_sid}: 'swim_stints' must be a list.")
            raw_stints = []

        for t_idx, raw_stint in enumerate(raw_stints):
            if not isinstance(raw_stint, dict):
                result.errors.append(f"{temp_sid}: stint at index {t_idx} is not an object.")
                continue

            temp_stint_id = str(raw_stint.get("temp_stint_id") or f"{temp_sid}_stint_{t_idx + 1:02d}")
            swim_name = str(raw_stint.get("swim_name") or "").strip()
            s_start_str = str(raw_stint.get("started_at") or "").strip()
            s_end_raw = raw_stint.get("ended_at")
            s_end_str = str(s_end_raw).strip() if s_end_raw not in (None, "") else None

            s_start_dt = parse_iso_timestamp(s_start_str)
            s_end_dt = parse_iso_timestamp(s_end_str) if s_end_str else None

            if not swim_name:
                result.errors.append(f"{temp_stint_id}: missing 'swim_name'.")
            elif swim_name.lower() == "unknown swim":
                result.anomalies.append(
                    AnomalyFlag(
                        level="warning",
                        entity_type="stint",
                        ref_id=temp_stint_id,
                        field_name="swim_name",
                        message=f"{temp_stint_id}: swim_name is 'Unknown Swim'.",
                    )
                )

            if s_start_dt is None:
                result.errors.append(f"{temp_stint_id}: invalid 'started_at' ({s_start_str!r}).")
            if s_end_str is not None and s_end_dt is None:
                result.errors.append(f"{temp_stint_id}: invalid 'ended_at' ({s_end_str!r}).")

            if s_start_dt and s_end_dt and s_end_dt < s_start_dt:
                result.anomalies.append(
                    AnomalyFlag(
                        level="warning",
                        entity_type="stint",
                        ref_id=temp_stint_id,
                        field_name="ended_at",
                        message=f"{temp_stint_id} ({swim_name}): ended_at ({s_end_str}) precedes started_at ({s_start_str}).",
                    )
                )

            if start_dt and s_start_dt and s_start_dt < start_dt:
                result.anomalies.append(
                    AnomalyFlag(
                        level="warning",
                        entity_type="stint",
                        ref_id=temp_stint_id,
                        field_name="started_at",
                        message=f"{temp_stint_id} ({swim_name}): started_at ({s_start_str}) is before session start_time ({start_str}).",
                    )
                )

            if end_dt and s_end_dt and s_end_dt > end_dt:
                result.anomalies.append(
                    AnomalyFlag(
                        level="warning",
                        entity_type="stint",
                        ref_id=temp_stint_id,
                        field_name="ended_at",
                        message=f"{temp_stint_id} ({swim_name}): ended_at ({s_end_str}) is after session end_time ({end_str}).",
                    )
                )

            stint_obj = {
                "temp_stint_id": temp_stint_id,
                "swim_name": swim_name or "Unknown Swim",
                "started_at": s_start_str,
                "ended_at": s_end_str,
            }
            prepared_stints.append(stint_obj)
            stints_by_temp_id[temp_stint_id] = stint_obj

        prepared_catches: list[dict[str, Any]] = []
        raw_catches = raw_sess.get("catches") or []
        if not isinstance(raw_catches, list):
            result.errors.append(f"{temp_sid}: 'catches' must be a list.")
            raw_catches = []

        for c_idx, raw_catch in enumerate(raw_catches):
            if not isinstance(raw_catch, dict):
                result.errors.append(f"{temp_sid}: catch at index {c_idx} is not an object.")
                continue

            catch_ref = f"{temp_sid}_catch_{c_idx + 1:02d}"
            carp_type = str(raw_catch.get("carp_type") or "").strip()
            rod = str(raw_catch.get("rod") or "").strip()
            caught_at_str = str(raw_catch.get("caught_at") or "").strip()
            caught_dt = parse_iso_timestamp(caught_at_str)

            if carp_type not in VALID_CARP_TYPES:
                result.errors.append(f"{catch_ref}: invalid carp_type '{carp_type}'.")
            if rod not in VALID_RODS:
                result.errors.append(f"{catch_ref}: invalid rod '{rod}'.")
            if caught_dt is None:
                result.errors.append(f"{catch_ref}: invalid or missing 'caught_at' ({caught_at_str!r}).")

            try:
                weight_grams = int(raw_catch.get("weight_grams"))
                if weight_grams <= 0:
                    result.errors.append(f"{catch_ref}: weight_grams must be positive ({weight_grams}).")
            except (TypeError, ValueError):
                weight_grams = 0
                result.errors.append(f"{catch_ref}: invalid 'weight_grams' ({raw_catch.get('weight_grams')!r}).")

            moon_pct = raw_catch.get("moon_illumination_pct")
            moon_phase = str(raw_catch.get("moon_phase") or "Unknown").strip()
            if _needs_moon_backfill(raw_catch) and caught_dt is not None:
                moon_pct, moon_phase = _compute_moon(caught_dt)
                result.moon_backfilled_count += 1
            else:
                try:
                    moon_pct = float(moon_pct) if moon_pct is not None else 0.0
                except (TypeError, ValueError):
                    moon_pct = 0.0

            linked_stint_id = str(raw_catch.get("temp_stint_id") or "").strip()
            linked_stint = stints_by_temp_id.get(linked_stint_id)
            if linked_stint_id and linked_stint is None:
                result.anomalies.append(
                    AnomalyFlag(
                        level="warning",
                        entity_type="catch",
                        ref_id=catch_ref,
                        field_name="temp_stint_id",
                        message=f"{catch_ref}: references unknown temp_stint_id '{linked_stint_id}'.",
                    )
                )

            if caught_dt and linked_stint:
                st_start = parse_iso_timestamp(linked_stint.get("started_at"))
                st_end = parse_iso_timestamp(linked_stint.get("ended_at"))
                if (st_start and caught_dt < st_start) or (st_end and caught_dt > st_end):
                    result.anomalies.append(
                        AnomalyFlag(
                            level="warning",
                            entity_type="catch",
                            ref_id=catch_ref,
                            field_name="caught_at",
                            message=(
                                f"{catch_ref} ({caught_at_str}) falls outside stint '{linked_stint_id}' "
                                f"window ({linked_stint.get('started_at')} to {linked_stint.get('ended_at')})."
                            ),
                        )
                    )

            catch_obj = {
                "catch_ref": catch_ref,
                "temp_stint_id": linked_stint_id or (prepared_stints[0]["temp_stint_id"] if prepared_stints else ""),
                "lake_name": str(raw_catch.get("lake_name") or lake_name).strip(),
                "swim_name": str(
                    raw_catch.get("swim_name")
                    or (linked_stint["swim_name"] if linked_stint else "Unknown Swim")
                ).strip(),
                "carp_type": carp_type,
                "rod": rod,
                "weight_grams": weight_grams,
                "caught_at": caught_at_str,
                "moon_illumination_pct": moon_pct,
                "moon_phase": moon_phase,
                "description": str(raw_catch.get("description") or ""),
                "notes": str(raw_catch.get("notes") or ""),
            }
            prepared_catches.append(catch_obj)

        result.sessions.append(
            {
                "temp_session_id": temp_sid,
                "lake_name": lake_name,
                "start_time": start_str,
                "end_time": end_str,
                "notes": notes,
                "swim_stints": prepared_stints,
                "catches": prepared_catches,
            }
        )

    return result