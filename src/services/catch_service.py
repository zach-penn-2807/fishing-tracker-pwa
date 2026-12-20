"""Pure headless catch, tackle, weather-enrichment, and photo lifecycle service.

Zero Streamlit or src.ui imports — shared by the Streamlit compatibility UI and future FastAPI routers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from src.database.db import (
    VALID_CARP_TYPES,
    VALID_RODS,
    delete_catch,
    delete_session,
    delete_swim_stint,
    find_stint_for_timestamp,
    get_catch_by_id,
    get_lake_location,
    get_photo_keys_for_session,
    get_photo_keys_for_stint,
    get_stint_by_id,
    log_catch,
    update_catch,
)
from src.utils.media import (
    MediaQuotaError,
    MediaStorageError,
    delete_catch_photos,
    upload_catch_photo,
)
from src.utils.moon import calculate_moon_details
from src.utils.weather import CatchEnvironment, UrlOpener, enrich_catch_environment

NONE_OPTION = "— None —"
ADD_NEW_OPTION = "+ Add new..."


# --- Typed Result Payloads ---


@dataclass(frozen=True)
class CatchMutationResult:
    """Structured result for catch creation and edit operations."""

    catch: dict[str, Any]
    stint_mismatch: dict[str, Any] | None
    notices: tuple[str, ...] = ()
    deleted_photos: int = 0


@dataclass(frozen=True)
class DeleteCatchResult:
    """Structured result for deleting a single catch and its attached photo."""

    catch_id: int
    deleted_rows: int
    deleted_photos: int


@dataclass(frozen=True)
class DeleteStintResult:
    """Structured result for deleting a swim stint, its catches, and orphaned photos."""

    deleted_stint_id: int
    session_id: int
    was_active: bool
    catches_deleted: int
    restored_stint: dict[str, Any] | None
    deleted_photos: int


@dataclass(frozen=True)
class DeleteSessionResult:
    """Structured result for deleting a session, its child records, and orphaned photos."""

    session_id: int
    sessions_deleted: int
    swim_stints_deleted: int
    catches_deleted: int
    deleted_photos: int


# --- Pure Datetime, Tackle & Caption Helpers ---


def parse_iso_dt(value: str | None) -> datetime | None:
    """Parse an optional ISO-8601 timestamp string into a datetime."""
    if not value:
        return None
    return datetime.fromisoformat(value)


def format_iso_minute(dt: datetime) -> str:
    """Format a datetime to canonical minute-precision ISO-8601 (YYYY-MM-DDTHH:MM)."""
    return dt.replace(second=0, microsecond=0).isoformat(timespec="minutes")


def combine_date_and_time(picked_date: date, picked_time: time) -> str:
    """Combine a selected date and HH:MM time into a canonical ISO minute string."""
    return format_iso_minute(datetime.combine(picked_date, picked_time))


def build_optional_select_options(
    known_values: list[str],
    current_value: str | None = None,
) -> tuple[list[str], int]:
    """Build dropdown options [None, *known, Add new...] and default selection index."""
    cleaned_map: dict[str, str] = {}
    for raw in known_values:
        cleaned = raw.strip()
        if cleaned and cleaned.casefold() not in cleaned_map:
            cleaned_map[cleaned.casefold()] = cleaned

    current_clean = current_value.strip() if current_value else ""
    if current_clean and current_clean.casefold() not in cleaned_map:
        cleaned_map[current_clean.casefold()] = current_clean

    sorted_values = sorted(cleaned_map.values(), key=str.casefold)
    options = [NONE_OPTION, *sorted_values, ADD_NEW_OPTION]

    if not current_clean:
        return options, 0

    target_key = current_clean.casefold()
    for idx, opt in enumerate(options):
        if opt.casefold() == target_key:
            return options, idx
    return options, 0


def resolve_optional_select_value(choice: str, custom_text: str = "") -> str | None:
    """Resolve an optional selectbox choice (plus custom input) into a clean value or None."""
    if choice == NONE_OPTION:
        return None
    if choice == ADD_NEW_OPTION:
        cleaned = custom_text.strip()
        return cleaned if cleaned else None
    cleaned = choice.strip()
    return cleaned if cleaned else None


def format_bait_rig_caption(bait: str | None, rig: str | None) -> str | None:
    """Build a subtle catch-card caption for saved bait/rig values, or None if both unset."""
    parts: list[str] = []
    if bait and bait.strip():
        parts.append(f"Bait: {bait.strip()}")
    if rig and rig.strip():
        parts.append(f"Rig: {rig.strip()}")
    return " • ".join(parts) if parts else None


def format_weather_caption(catch: Mapping[str, Any]) -> str | None:
    """Build a compact catch-card weather caption, or None if no weather fields are saved."""
    parts: list[str] = []
    pressure = catch.get("air_pressure_hpa")
    trend = catch.get("pressure_trend")
    if pressure is not None:
        pressure_str = f"{float(pressure):.1f} hPa"
        if trend:
            pressure_str = f"{pressure_str} ({trend})"
        parts.append(pressure_str)

    wind_dir = catch.get("wind_direction")
    wind_speed = catch.get("wind_speed_mph")
    if wind_dir and wind_speed is not None:
        parts.append(f"Wind: {wind_dir} {float(wind_speed):.1f} mph")
    elif wind_speed is not None:
        parts.append(f"Wind: {float(wind_speed):.1f} mph")
    elif wind_dir:
        parts.append(f"Wind: {wind_dir}")

    temp_c = catch.get("temperature_c")
    if temp_c is not None:
        parts.append(f"{float(temp_c):.1f}°C")

    return " • ".join(parts) if parts else None


# --- Weather & Photo Lifecycle Helpers ---


def resolve_environment_for_new_catch(
    lake_name: str,
    caught_at: str,
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Fetch non-blocking weather + moonrise/moonset kwargs for a newly logged catch."""
    loc = get_lake_location(lake_name, db_path=db_path)
    if loc is None:
        return (
            CatchEnvironment().to_db_kwargs(),
            f"No coordinates saved for '{lake_name}' — add them in Conditions or Dev Tools to auto-fill weather.",
        )

    env = enrich_catch_environment(
        caught_at,
        float(loc["latitude"]),
        float(loc["longitude"]),
        now=now,
        opener=opener,
    )
    notice = (
        None
        if env.weather_fetched
        else "Weather offline or timed out — catch saved! Use Backfill in Dev Tools later."
    )
    return env.to_db_kwargs(), notice


def resolve_environment_for_catch_edit(
    lake_name: str,
    old_caught_at: str,
    new_caught_at: str,
    *,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Recalculate weather + moonrise/moonset only when caught_at changes.

    Returns an empty dict when caught_at is unchanged so update_catch() preserves existing
    automated fields via sentinel defaults. Clears stale weather to None if offline/unconfigured.
    """
    if new_caught_at == old_caught_at:
        return {}, None

    loc = get_lake_location(lake_name, db_path=db_path)
    if loc is None:
        return (
            CatchEnvironment().to_db_kwargs(),
            f"Catch time updated — cleared stale weather (no coordinates saved for '{lake_name}').",
        )

    env = enrich_catch_environment(
        new_caught_at,
        float(loc["latitude"]),
        float(loc["longitude"]),
        now=now,
        opener=opener,
    )
    notice = (
        None
        if env.weather_fetched
        else "Catch time updated offline — cleared stale weather (use Backfill in Dev Tools later)."
    )
    return env.to_db_kwargs(), notice


def upload_optional_catch_photo(
    raw_bytes: bytes | None,
    *,
    db_path: Path | str | None = None,
    **media_kwargs: Any,
) -> tuple[str | None, str | None]:
    """Process and store an optional new-catch photo without blocking catch creation.

    Returns ``(photo_key, notice)``. On upload/validation failure, returns ``(None, warning)``
    so the catch still saves immediately and the user can attach a photo later in Edit.
    """
    if not raw_bytes:
        return None, None
    try:
        key = upload_catch_photo(raw_bytes, db_path=db_path, **media_kwargs)
        return key, None
    except (ValueError, MediaQuotaError) as err:
        return None, f"Catch saved without photo: {err}"
    except MediaStorageError as err:
        return None, f"{err} Attach it later in Edit."


def resolve_photo_for_catch_edit(
    existing_photo_key: str | None,
    new_raw_bytes: bytes | None,
    *,
    remove_photo: bool = False,
    db_path: Path | str | None = None,
    **media_kwargs: Any,
) -> tuple[dict[str, Any], list[str], str | None]:
    """Resolve DB update kwargs and post-commit obsolete keys for inline catch edits.

    Returns ``(update_kwargs, obsolete_keys_to_delete, notice)``.
    An empty ``update_kwargs`` dict preserves the existing ``photo_key`` via sentinel defaults.
    """
    existing = existing_photo_key.strip() if existing_photo_key else None

    if new_raw_bytes:
        try:
            new_key = upload_catch_photo(new_raw_bytes, db_path=db_path, **media_kwargs)
        except (ValueError, MediaQuotaError) as err:
            return {}, [], f"Photo not updated: {err}"
        except MediaStorageError as err:
            return {}, [], f"Photo not updated: {err}"

        obsolete = [existing] if existing and existing != new_key else []
        return {"photo_key": new_key}, obsolete, None

    if remove_photo and existing:
        return {"photo_key": None}, [existing], None

    return {}, [], None


def cleanup_deleted_catch_photos(
    photo_keys: Iterable[str | None],
    *,
    db_path: Path | str | None = None,
    on_photos_deleted: Callable[[], None] | None = None,
    **media_kwargs: Any,
) -> int:
    """Delete orphaned photo objects after a DB commit and invoke optional cache callback."""
    keys = [k for k in photo_keys if k and k.strip()]
    if not keys:
        return 0
    removed = delete_catch_photos(keys, db_path=db_path, **media_kwargs)
    if on_photos_deleted is not None:
        on_photos_deleted()
    return removed


# --- Unified CRUD Orchestrators ---


def _normalize_optional_key(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _validate_core_catch_fields(
    *,
    carp_type: str,
    rod: str,
    weight_grams: int,
    swim_name: str,
) -> tuple[int, str]:
    if carp_type not in VALID_CARP_TYPES:
        raise ValueError(f"Invalid carp_type: {carp_type}")
    if rod not in VALID_RODS:
        raise ValueError(f"Invalid rod: {rod}")
    if isinstance(weight_grams, bool):
        raise ValueError("Weight must be an integer greater than zero.")
    weight_int = int(weight_grams)
    if weight_int <= 0:
        raise ValueError("Weight must be greater than zero.")
    clean_swim = swim_name.strip() if isinstance(swim_name, str) else ""
    if not clean_swim:
        raise ValueError("Swim name cannot be empty.")
    return weight_int, clean_swim


def create_catch_record(
    *,
    session_id: int,
    lake_name: str,
    swim_name: str,
    carp_type: str,
    rod: str,
    weight_grams: int,
    caught_at: str | None = None,
    swim_stint_id: int | None = None,
    confirm_stint_id: int | None = None,
    description: str = "",
    notes: str = "",
    bait: str | None = None,
    rig: str | None = None,
    photo_bytes: bytes | None = None,
    photo_key: str | None = None,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
    media_kwargs: Mapping[str, Any] | None = None,
) -> CatchMutationResult:
    """Create a catch with moon + weather enrichment, optional photo upload, and stint-mismatch check.

    Saves immediately (eliminating orphaned photos if a user abandons a mismatch prompt) and
    returns ``stint_mismatch`` when ``caught_at`` falls inside a different stint in the session.
    Pass ``confirm_stint_id`` to assign directly to a specific stint in ``session_id`` upfront.
    """
    clean_lake = lake_name.strip() if isinstance(lake_name, str) else ""
    if not clean_lake:
        raise ValueError("Lake name cannot be empty.")

    clean_photo_key = _normalize_optional_key(photo_key)
    if photo_bytes and clean_photo_key is not None:
        raise ValueError("Pass either photo_bytes or photo_key, not both.")

    ts = caught_at or format_iso_minute(datetime.now())
    caught_dt = datetime.fromisoformat(ts)

    if confirm_stint_id is not None:
        confirmed_stint = get_stint_by_id(int(confirm_stint_id), db_path=db_path)
        if confirmed_stint is None or int(confirmed_stint["session_id"]) != int(session_id):
            raise ValueError(
                f"Swim stint {confirm_stint_id} does not belong to session {session_id}."
            )
        target_stint_id: int | None = int(confirmed_stint["id"])
        target_swim_name = str(confirmed_stint["swim_name"])
    else:
        target_stint_id = swim_stint_id
        target_swim_name = swim_name

    weight_int, clean_swim = _validate_core_catch_fields(
        carp_type=carp_type,
        rod=rod,
        weight_grams=weight_grams,
        swim_name=target_swim_name,
    )

    matched_stint = find_stint_for_timestamp(session_id, ts, db_path=db_path)
    if (
        confirm_stint_id is None
        and target_stint_id is None
        and matched_stint is not None
        and str(matched_stint["swim_name"]).strip() == clean_swim
    ):
        target_stint_id = int(matched_stint["id"])

    moon_info = calculate_moon_details(caught_dt)
    env_kwargs, env_notice = resolve_environment_for_new_catch(
        lake_name=clean_lake,
        caught_at=ts,
        db_path=db_path,
        now=now,
        opener=opener,
    )

    extra_media = dict(media_kwargs) if media_kwargs else {}
    uploaded_fresh_key: str | None = None
    photo_notice: str | None = None
    if photo_bytes:
        uploaded_fresh_key, photo_notice = upload_optional_catch_photo(
            photo_bytes,
            db_path=db_path,
            **extra_media,
        )
        resolved_photo_key = uploaded_fresh_key
    else:
        resolved_photo_key = clean_photo_key

    try:
        catch_id = log_catch(
            session_id=session_id,
            lake_name=clean_lake,
            swim_name=clean_swim,
            carp_type=carp_type,
            rod=rod,
            weight_grams=weight_int,
            caught_at=ts,
            swim_stint_id=target_stint_id,
            moon_illumination_pct=moon_info["illumination_pct"],
            moon_phase=moon_info["phase_name"],
            description=description,
            notes=notes,
            db_path=db_path,
            bait=bait,
            rig=rig,
            photo_key=resolved_photo_key,
            **env_kwargs,
        )
    except Exception:
        if uploaded_fresh_key:
            cleanup_deleted_catch_photos([uploaded_fresh_key], db_path=db_path, **extra_media)
        raise

    saved = get_catch_by_id(catch_id, db_path=db_path)
    assert saved is not None

    stint_mismatch: dict[str, Any] | None = None
    if matched_stint and (
        matched_stint["id"] != saved["swim_stint_id"]
        or matched_stint["swim_name"] != saved["swim_name"]
    ):
        stint_mismatch = matched_stint

    notices = tuple(msg for msg in (env_notice, photo_notice) if msg)
    return CatchMutationResult(
        catch=saved,
        stint_mismatch=stint_mismatch,
        notices=notices,
    )


def edit_catch_record(
    catch_id: int,
    *,
    carp_type: str = ...,  # type: ignore[assignment]
    rod: str = ...,  # type: ignore[assignment]
    weight_grams: int = ...,  # type: ignore[assignment]
    swim_name: str = ...,  # type: ignore[assignment]
    caught_at: str = ...,  # type: ignore[assignment]
    description: str = ...,  # type: ignore[assignment]
    notes: str = ...,  # type: ignore[assignment]
    swim_stint_id: int | None = ...,  # type: ignore[assignment]
    bait: str | None = ...,  # type: ignore[assignment]
    rig: str | None = ...,  # type: ignore[assignment]
    photo_bytes: bytes | None = None,
    photo_key: str | None = ...,  # type: ignore[assignment]
    remove_photo: bool = False,
    db_path: Path | str | None = None,
    now: datetime | None = None,
    opener: UrlOpener | None = None,
    on_photos_deleted: Callable[[], None] | None = None,
    media_kwargs: Mapping[str, Any] | None = None,
) -> CatchMutationResult:
    """Edit an existing catch with sentinel partial-update support, weather recalc, and photo cleanup."""
    if photo_bytes and photo_key is not ...:
        raise ValueError("Pass either photo_bytes or photo_key, not both.")
    if remove_photo and photo_key is not ... and photo_key is not None:
        raise ValueError("Cannot set photo_key and remove_photo=True at the same time.")

    existing = get_catch_by_id(catch_id, db_path=db_path)
    if existing is None:
        raise LookupError(f"Catch {catch_id} not found.")

    final_carp_type = existing["carp_type"] if carp_type is ... else carp_type
    final_rod = existing["rod"] if rod is ... else rod
    final_weight_raw = int(existing["weight_grams"]) if weight_grams is ... else weight_grams
    final_swim_raw = existing["swim_name"] if swim_name is ... else swim_name
    final_caught_at = existing["caught_at"] if caught_at is ... else caught_at
    final_description = (existing.get("description") or "") if description is ... else description
    final_notes = (existing.get("notes") or "") if notes is ... else notes

    weight_int, clean_swim = _validate_core_catch_fields(
        carp_type=final_carp_type,
        rod=final_rod,
        weight_grams=final_weight_raw,
        swim_name=final_swim_raw,
    )
    if final_caught_at != existing["caught_at"]:
        datetime.fromisoformat(final_caught_at)

    env_kwargs, env_notice = resolve_environment_for_catch_edit(
        lake_name=existing["lake_name"],
        old_caught_at=existing["caught_at"],
        new_caught_at=final_caught_at,
        db_path=db_path,
        now=now,
        opener=opener,
    )

    extra_media = dict(media_kwargs) if media_kwargs else {}
    existing_photo = _normalize_optional_key(existing.get("photo_key"))
    uploaded_fresh_key: str | None = None
    photo_kwargs: dict[str, Any] = {}
    obsolete_keys: list[str] = []
    photo_notice: str | None = None

    if photo_bytes or remove_photo:
        photo_kwargs, obsolete_keys, photo_notice = resolve_photo_for_catch_edit(
            existing_photo_key=existing_photo,
            new_raw_bytes=photo_bytes,
            remove_photo=remove_photo,
            db_path=db_path,
            **extra_media,
        )
        if photo_bytes and photo_kwargs.get("photo_key"):
            uploaded_fresh_key = str(photo_kwargs["photo_key"])
    elif photo_key is not ...:
        normalized_new = _normalize_optional_key(photo_key)
        photo_kwargs = {"photo_key": normalized_new}
        if existing_photo and existing_photo != normalized_new:
            obsolete_keys = [existing_photo]

    try:
        outcome = update_catch(
            catch_id=catch_id,
            carp_type=final_carp_type,
            rod=final_rod,
            weight_grams=weight_int,
            swim_name=clean_swim,
            caught_at=final_caught_at,
            description=final_description,
            notes=final_notes,
            swim_stint_id=swim_stint_id,
            db_path=db_path,
            bait=bait,
            rig=rig,
            **env_kwargs,
            **photo_kwargs,
        )
    except Exception:
        if uploaded_fresh_key:
            cleanup_deleted_catch_photos([uploaded_fresh_key], db_path=db_path, **extra_media)
        raise

    deleted_photos = cleanup_deleted_catch_photos(
        obsolete_keys,
        db_path=db_path,
        on_photos_deleted=on_photos_deleted,
        **extra_media,
    )

    notices = tuple(msg for msg in (env_notice, photo_notice) if msg)
    return CatchMutationResult(
        catch=outcome["catch"],
        stint_mismatch=outcome["stint_mismatch"],
        notices=notices,
        deleted_photos=deleted_photos,
    )


def delete_catch_with_media(
    catch_id: int,
    *,
    db_path: Path | str | None = None,
    on_photos_deleted: Callable[[], None] | None = None,
    **media_kwargs: Any,
) -> DeleteCatchResult:
    """Delete a catch record and remove its attached photo object post-commit."""
    existing = get_catch_by_id(catch_id, db_path=db_path)
    if existing is None:
        raise LookupError(f"Catch {catch_id} not found.")

    old_photo_key = existing.get("photo_key")
    deleted_rows = delete_catch(catch_id, db_path=db_path)
    deleted_photos = cleanup_deleted_catch_photos(
        [old_photo_key],
        db_path=db_path,
        on_photos_deleted=on_photos_deleted,
        **media_kwargs,
    )
    return DeleteCatchResult(
        catch_id=catch_id,
        deleted_rows=deleted_rows,
        deleted_photos=deleted_photos,
    )


def delete_stint_with_media(
    stint_id: int,
    *,
    db_path: Path | str | None = None,
    on_photos_deleted: Callable[[], None] | None = None,
    **media_kwargs: Any,
) -> DeleteStintResult:
    """Delete a swim stint (reopening the previous stint if active) and clean up orphaned photos."""
    photo_keys = get_photo_keys_for_stint(stint_id, db_path=db_path)
    outcome = delete_swim_stint(stint_id, db_path=db_path)
    deleted_photos = cleanup_deleted_catch_photos(
        photo_keys,
        db_path=db_path,
        on_photos_deleted=on_photos_deleted,
        **media_kwargs,
    )
    return DeleteStintResult(
        deleted_stint_id=int(outcome["deleted_stint_id"]),
        session_id=int(outcome["session_id"]),
        was_active=bool(outcome["was_active"]),
        catches_deleted=int(outcome["catches_deleted"]),
        restored_stint=outcome["restored_stint"],
        deleted_photos=deleted_photos,
    )


def delete_session_with_media(
    session_id: int,
    *,
    db_path: Path | str | None = None,
    on_photos_deleted: Callable[[], None] | None = None,
    **media_kwargs: Any,
) -> DeleteSessionResult:
    """Delete a session and its stints/catches, then clean up all orphaned catch photos post-commit."""
    photo_keys = get_photo_keys_for_session(session_id, db_path=db_path)
    counts = delete_session(session_id, db_path=db_path)
    deleted_photos = cleanup_deleted_catch_photos(
        photo_keys,
        db_path=db_path,
        on_photos_deleted=on_photos_deleted,
        **media_kwargs,
    )
    return DeleteSessionResult(
        session_id=session_id,
        sessions_deleted=int(counts["sessions"]),
        swim_stints_deleted=int(counts["swim_stints"]),
        catches_deleted=int(counts["catches"]),
        deleted_photos=deleted_photos,
    )
