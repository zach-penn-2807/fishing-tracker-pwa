"""Pure offline queue contract, online context snapshot builder, and chronological sync engine."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.database.db import (
    VALID_CARP_TYPES,
    VALID_RODS,
    end_session,
    find_stint_for_timestamp,
    get_active_session,
    get_catch_match_keys,
    get_lake_location,
    get_tackle_options,
    log_catch,
    start_session,
    switch_swim,
)
from src.utils.transfer import make_catch_match_key, parse_iso_timestamp
from src.utils.weather import DEFAULT_TIMEOUT_SECONDS, UrlOpener, enrich_catch_environment

OFFLINE_QUEUE_STORAGE_KEY = "dad_fishing_offline_queue_v1"
OFFLINE_CONTEXT_STORAGE_KEY = "dad_fishing_offline_context_v1"

VALID_OFFLINE_EVENT_TYPES = ("start_session", "switch_swim", "catch", "end_session")
_EVENT_TYPE_PRIORITY: dict[str, int] = {
    "start_session": 0,
    "switch_swim": 1,
    "catch": 2,
    "end_session": 3,
}


@dataclass(frozen=True)
class SyncedEventSummary:
    """Human-readable record of a single offline event that synced cleanly."""

    event_id: str
    event_type: str
    label: str
    timestamp: str
    weather_enriched: bool = False
    carp_type: str | None = None
    weight_grams: int | None = None
    rod: str | None = None


@dataclass(frozen=True)
class FailedEventSummary:
    """Record of an offline event that failed to sync and remains queued for retry."""

    event_id: str
    event_type: str
    label: str
    reason: str
    carp_type: str | None = None
    weight_grams: int | None = None
    rod: str | None = None


@dataclass(frozen=True)
class OfflineSyncReport:
    """Structured outcome of a single offline-queue sync run."""

    total_received: int = 0
    synced: tuple[SyncedEventSummary, ...] = ()
    skipped_duplicates: tuple[SyncedEventSummary, ...] = ()
    failed: tuple[FailedEventSummary, ...] = ()
    clearable_event_ids: tuple[str, ...] = ()

    @property
    def synced_count(self) -> int:
        return len(self.synced)

    @property
    def duplicate_count(self) -> int:
        return len(self.skipped_duplicates)

    @property
    def failed_count(self) -> int:
        return len(self.failed)

    @property
    def has_activity(self) -> bool:
        return bool(self.synced or self.skipped_duplicates or self.failed)


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _clean_optional_text(value: Any) -> str | None:
    cleaned = _clean_text(value)
    return cleaned if cleaned else None


def _extract_catch_metadata(
    event: Mapping[str, Any],
) -> tuple[str | None, int | None, str | None]:
    """Best-effort extract (carp_type, weight_grams, rod) for catch events."""
    if _clean_text(event.get("type")) != "catch":
        return None, None, None
    carp_type = _clean_optional_text(event.get("carp_type"))
    rod = _clean_optional_text(event.get("rod"))
    raw_weight = event.get("weight_grams")
    weight_grams: int | None = None
    if raw_weight is not None and not isinstance(raw_weight, bool):
        try:
            parsed_weight = int(raw_weight)
        except (TypeError, ValueError):
            parsed_weight = 0
        if parsed_weight > 0:
            weight_grams = parsed_weight
    return carp_type, weight_grams, rod


def _to_sort_key_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _extract_event_timestamp(event: dict[str, Any]) -> str:
    """Read canonical timestamp from an offline event ('timestamp' or 'caught_at')."""
    return _clean_text(event.get("timestamp") or event.get("caught_at"))


def _build_event_label(event: dict[str, Any]) -> str:
    event_type = _clean_text(event.get("type")) or "event"
    if event_type == "start_session":
        lake = _clean_text(event.get("lake_name")) or "Unknown Lake"
        swim = _clean_text(event.get("swim_name")) or "Unknown Swim"
        return f"Start session: {lake} ({swim})"
    if event_type == "switch_swim":
        swim = _clean_text(event.get("swim_name")) or "Unknown Swim"
        return f"Switch swim: {swim}"
    if event_type == "catch":
        carp_type = _clean_text(event.get("carp_type")) or "Carp"
        rod = _clean_text(event.get("rod")) or "?"
        weight_grams = event.get("weight_grams")
        return f"{carp_type} ({weight_grams}g, {rod} rod)"
    if event_type == "end_session":
        return "End session"
    return event_type


def build_offline_context_snapshot(
    db_path: Path | str | None = None,
    *,
    primary_unit: str = "lb",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a lightweight read-only snapshot of active session & tackle options for the offline queue."""
    active = get_active_session(db_path=db_path)
    tackle = get_tackle_options(db_path=db_path)

    active_payload: dict[str, Any] | None = None
    if active is not None:
        active_stint = active.get("active_stint")
        active_payload = {
            "session_id": int(active["id"]),
            "lake_name": str(active["lake_name"]),
            "swim_name": str(active_stint["swim_name"]) if active_stint else "",
            "start_time": str(active["start_time"]),
        }

    unit = "kg" if str(primary_unit).strip().lower() == "kg" else "lb"
    stamp = (now if now is not None else datetime.now(UTC)).isoformat(timespec="seconds")

    return {
        "active_session": active_payload,
        "known_lakes": tackle["lakes"],
        "known_swims_by_lake": tackle["swims_by_lake"],
        "all_swims": tackle["all_swims"],
        "known_baits": tackle["baits"],
        "known_rigs": tackle["rigs"],
        "primary_unit": unit,
        "updated_at": stamp,
    }


def _partition_and_sort_events(
    raw_events: Sequence[Any],
) -> tuple[list[tuple[str, dict[str, Any]]], list[FailedEventSummary]]:
    """Validate basic event shape/timestamps and return chronologically sorted events + early failures."""
    sortable: list[tuple[datetime, int, int, str, dict[str, Any]]] = []
    early_failures: list[FailedEventSummary] = []

    for idx, item in enumerate(raw_events):
        if not isinstance(item, dict):
            early_failures.append(
                FailedEventSummary(
                    event_id=f"invalid_{idx}",
                    event_type="unknown",
                    label=f"Queue item #{idx + 1}",
                    reason="Queued item is not a valid JSON object.",
                )
            )
            continue

        event_id = _clean_text(item.get("event_id"))
        event_type = _clean_text(item.get("type"))
        label = _build_event_label(item)
        carp_type, weight_grams, rod = _extract_catch_metadata(item)

        if not event_id:
            early_failures.append(
                FailedEventSummary(
                    event_id=f"missing_id_{idx}",
                    event_type=event_type or "unknown",
                    label=label,
                    reason="Missing required event_id.",
                    carp_type=carp_type,
                    weight_grams=weight_grams,
                    rod=rod,
                )
            )
            continue

        if event_type not in _EVENT_TYPE_PRIORITY:
            early_failures.append(
                FailedEventSummary(
                    event_id=event_id,
                    event_type=event_type or "unknown",
                    label=label,
                    reason=f"Unsupported offline event type '{event_type}'.",
                )
            )
            continue

        ts_str = _extract_event_timestamp(item)
        parsed_dt = parse_iso_timestamp(ts_str)
        if parsed_dt is None:
            early_failures.append(
                FailedEventSummary(
                    event_id=event_id,
                    event_type=event_type,
                    label=label,
                    reason=f"Invalid or missing timestamp ({ts_str!r}).",
                    carp_type=carp_type,
                    weight_grams=weight_grams,
                    rod=rod,
                )
            )
            continue

        sortable.append(
            (_to_sort_key_utc(parsed_dt), _EVENT_TYPE_PRIORITY[event_type], idx, event_id, item)
        )

    sortable.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
    ordered = [(entry[3], entry[4]) for entry in sortable]
    return ordered, early_failures


def _replay_start_session(
    event_id: str,
    event: dict[str, Any],
    ts: str,
    db_path: Path | str | None,
) -> tuple[SyncedEventSummary, bool]:
    lake_name = _clean_text(event.get("lake_name"))
    swim_name = _clean_text(event.get("swim_name"))
    notes = _clean_text(event.get("notes"))

    if not lake_name:
        raise ValueError("Start session requires a lake_name.")
    if not swim_name:
        raise ValueError("Start session requires a swim_name.")

    active = get_active_session(db_path=db_path)
    if (
        active is not None
        and str(active["lake_name"]).strip().casefold() == lake_name.casefold()
        and str(active["start_time"]).strip() == ts
    ):
        return (
            SyncedEventSummary(
                event_id=event_id,
                event_type="start_session",
                label=f"Start session: {lake_name} ({swim_name})",
                timestamp=ts,
            ),
            True,
        )

    start_session(
        lake_name=lake_name,
        starting_swim=swim_name,
        start_time=ts,
        notes=notes,
        db_path=db_path,
    )
    return (
        SyncedEventSummary(
            event_id=event_id,
            event_type="start_session",
            label=f"Start session: {lake_name} ({swim_name})",
            timestamp=ts,
        ),
        False,
    )


def _replay_switch_swim(
    event_id: str,
    event: dict[str, Any],
    ts: str,
    db_path: Path | str | None,
) -> tuple[SyncedEventSummary, bool]:
    swim_name = _clean_text(event.get("swim_name"))
    lake_name = _clean_text(event.get("lake_name"))
    if not swim_name:
        raise ValueError("Switch swim requires a swim_name.")

    active = get_active_session(db_path=db_path)
    if active is None:
        if not lake_name:
            raise ValueError("Cannot switch swim without an active session or lake_name.")
        start_session(
            lake_name=lake_name,
            starting_swim=swim_name,
            start_time=ts,
            db_path=db_path,
        )
        return (
            SyncedEventSummary(
                event_id=event_id,
                event_type="switch_swim",
                label=f"Switch swim: {swim_name} ({lake_name})",
                timestamp=ts,
            ),
            False,
        )

    active_stint = active.get("active_stint")
    if (
        active_stint is not None
        and str(active_stint["swim_name"]).strip().casefold() == swim_name.casefold()
        and str(active_stint["started_at"]).strip() == ts
    ):
        return (
            SyncedEventSummary(
                event_id=event_id,
                event_type="switch_swim",
                label=f"Switch swim: {swim_name}",
                timestamp=ts,
            ),
            True,
        )

    switch_swim(
        session_id=int(active["id"]),
        new_swim_name=swim_name,
        switched_at=ts,
        db_path=db_path,
    )
    return (
        SyncedEventSummary(
            event_id=event_id,
            event_type="switch_swim",
            label=f"Switch swim: {swim_name}",
            timestamp=ts,
        ),
        False,
    )


def _replay_catch(
    event_id: str,
    event: dict[str, Any],
    ts: str,
    db_path: Path | str | None,
    existing_match_keys: set[tuple[str, int, str, str]],
    *,
    now: datetime | None,
    timeout: float,
    opener: UrlOpener | None,
    enrich_fn: Callable[..., Any],
    location_cache: dict[str, dict[str, Any] | None] | None = None,
) -> tuple[SyncedEventSummary, bool]:
    carp_type = _clean_text(event.get("carp_type"))
    rod = _clean_text(event.get("rod"))
    raw_weight = event.get("weight_grams")

    if carp_type not in VALID_CARP_TYPES:
        raise ValueError(f"Invalid carp_type '{carp_type}'.")
    if rod not in VALID_RODS:
        raise ValueError(f"Invalid rod '{rod}'.")
    if isinstance(raw_weight, bool):
        raise ValueError("Invalid weight_grams.")
    try:
        weight_grams = int(raw_weight)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid weight_grams ({raw_weight!r}).") from exc
    if weight_grams <= 0:
        raise ValueError("weight_grams must be greater than zero.")

    label = f"{carp_type} ({weight_grams}g, {rod} rod)"
    match_key = make_catch_match_key(
        {
            "caught_at": ts,
            "weight_grams": weight_grams,
            "carp_type": carp_type,
            "rod": rod,
        }
    )
    if match_key in existing_match_keys:
        return (
            SyncedEventSummary(
                event_id=event_id,
                event_type="catch",
                label=label,
                timestamp=ts,
                carp_type=carp_type,
                weight_grams=weight_grams,
                rod=rod,
            ),
            True,
        )

    event_lake = _clean_text(event.get("lake_name"))
    event_swim = _clean_text(event.get("swim_name"))
    active = get_active_session(db_path=db_path)

    use_active = (
        active is not None
        and (
            not event_lake
            or str(active["lake_name"]).strip().casefold() == event_lake.casefold()
        )
    )

    if use_active and active is not None:
        session_id = int(active["id"])
        lake_name = str(active["lake_name"])
        matched_stint = find_stint_for_timestamp(session_id, ts, db_path=db_path)
        fallback_stint = active.get("active_stint")
        chosen_stint = matched_stint or fallback_stint
        swim_stint_id = int(chosen_stint["id"]) if chosen_stint else None
        swim_name = (
            str(chosen_stint["swim_name"])
            if chosen_stint
            else (event_swim or "Unknown Swim")
        )
    else:
        if not event_lake:
            raise ValueError("Cannot log catch without an active session or lake_name.")
        target_swim = event_swim or "Unknown Swim"
        session_id = start_session(
            lake_name=event_lake,
            starting_swim=target_swim,
            start_time=ts,
            db_path=db_path,
        )
        new_active = get_active_session(db_path=db_path)
        active_stint = new_active.get("active_stint") if new_active else None
        lake_name = event_lake
        swim_stint_id = int(active_stint["id"]) if active_stint else None
        swim_name = str(active_stint["swim_name"]) if active_stint else target_swim

    lake_key = lake_name.strip().casefold()
    if location_cache is not None and lake_key in location_cache:
        location = location_cache[lake_key]
    else:
        location = get_lake_location(lake_name, db_path=db_path)
        if location_cache is not None:
            location_cache[lake_key] = location
    env_kwargs: dict[str, Any] = {}
    weather_enriched = False
    if location is not None:
        env = enrich_fn(
            ts,
            float(location["latitude"]),
            float(location["longitude"]),
            now=now,
            timeout=timeout,
            opener=opener,
        )
        env_kwargs = env.to_db_kwargs()
        weather_enriched = bool(env.weather_fetched)

    log_catch(
        session_id=session_id,
        lake_name=lake_name,
        swim_name=swim_name,
        carp_type=carp_type,
        rod=rod,
        weight_grams=weight_grams,
        caught_at=ts,
        swim_stint_id=swim_stint_id,
        description=_clean_text(event.get("description")),
        notes=_clean_text(event.get("notes")),
        db_path=db_path,
        bait=_clean_optional_text(event.get("bait")),
        rig=_clean_optional_text(event.get("rig")),
        **env_kwargs,
    )
    existing_match_keys.add(match_key)

    return (
        SyncedEventSummary(
            event_id=event_id,
            event_type="catch",
            label=label,
            timestamp=ts,
            weather_enriched=weather_enriched,
            carp_type=carp_type,
            weight_grams=weight_grams,
            rod=rod,
        ),
        False,
    )


def _replay_end_session(
    event_id: str,
    ts: str,
    db_path: Path | str | None,
) -> tuple[SyncedEventSummary, bool]:
    active = get_active_session(db_path=db_path)
    if active is None:
        return (
            SyncedEventSummary(
                event_id=event_id,
                event_type="end_session",
                label="End session",
                timestamp=ts,
            ),
            True,
        )

    end_session(session_id=int(active["id"]), end_time=ts, db_path=db_path)
    return (
        SyncedEventSummary(
            event_id=event_id,
            event_type="end_session",
            label=f"End session: {active['lake_name']}",
            timestamp=ts,
        ),
        False,
    )


def sync_offline_queue(
    raw_events: Sequence[Any],
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: UrlOpener | None = None,
    enrich_fn: Callable[..., Any] = enrich_catch_environment,
) -> OfflineSyncReport:
    """Replay queued offline bankside events chronologically into the database.

    Attaches catches and swim switches to the currently active session when open on the
    same lake, enforces the 4-field catch duplicate guard, runs non-blocking moon/weather
    enrichment, and returns only verified synced or duplicate event IDs for clearing.
    """
    if not raw_events:
        return OfflineSyncReport()

    ordered_events, failed = _partition_and_sort_events(raw_events)
    existing_match_keys = get_catch_match_keys(db_path=db_path)
    location_cache: dict[str, dict[str, Any] | None] = {}

    synced: list[SyncedEventSummary] = []
    skipped_duplicates: list[SyncedEventSummary] = []
    clearable_ids: list[str] = []

    for event_id, event in ordered_events:
        event_type = _clean_text(event.get("type"))
        ts = _extract_event_timestamp(event)
        try:
            if event_type == "start_session":
                summary, was_duplicate = _replay_start_session(event_id, event, ts, db_path)
            elif event_type == "switch_swim":
                summary, was_duplicate = _replay_switch_swim(event_id, event, ts, db_path)
            elif event_type == "catch":
                summary, was_duplicate = _replay_catch(
                    event_id,
                    event,
                    ts,
                    db_path,
                    existing_match_keys,
                    now=now,
                    timeout=timeout,
                    opener=opener,
                    enrich_fn=enrich_fn,
                    location_cache=location_cache,
                )
            elif event_type == "end_session":
                summary, was_duplicate = _replay_end_session(event_id, ts, db_path)
            else:
                raise ValueError(f"Unsupported event type '{event_type}'.")
        except Exception as exc:
            carp_type, weight_grams, rod = _extract_catch_metadata(event)
            failed.append(
                FailedEventSummary(
                    event_id=event_id,
                    event_type=event_type or "unknown",
                    label=_build_event_label(event),
                    reason=str(exc),
                    carp_type=carp_type,
                    weight_grams=weight_grams,
                    rod=rod,
                )
            )
            continue

        clearable_ids.append(event_id)
        if was_duplicate:
            skipped_duplicates.append(summary)
        else:
            synced.append(summary)

    return OfflineSyncReport(
        total_received=len(raw_events),
        synced=tuple(synced),
        skipped_duplicates=tuple(skipped_duplicates),
        failed=tuple(failed),
        clearable_event_ids=tuple(clearable_ids),
    )