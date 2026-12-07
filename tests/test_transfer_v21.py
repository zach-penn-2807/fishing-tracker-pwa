"""Unit and DB integration tests for v2.1 JSON transfer validation, import, and export."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.database.db import get_all_lake_locations, init_db, query_catches
from src.database.transfer_db import export_v2_bundle, import_v2_bundle
from src.utils.transfer import (
    CURRENT_FORMAT_VERSION,
    make_catch_match_key,
    prepare_import_bundle,
)


def _sample_v20_bundle() -> dict:
    return {
        "format_version": "2.0",
        "source": "legacy_export",
        "sessions": [
            {
                "temp_session_id": "sess_001",
                "lake_name": "Pit 2",
                "start_time": "2026-05-10T18:00",
                "end_time": "2026-05-11T10:00",
                "notes": "Overnighter",
                "swim_stints": [
                    {
                        "temp_stint_id": "stint_001",
                        "swim_name": "The Point",
                        "started_at": "2026-05-10T18:00",
                        "ended_at": "2026-05-11T10:00",
                    }
                ],
                "catches": [
                    {
                        "temp_stint_id": "stint_001",
                        "carp_type": "Mirror",
                        "rod": "Left",
                        "weight_grams": 13608,
                        "caught_at": "2026-05-11T04:15",
                        "moon_illumination_pct": 42.5,
                        "moon_phase": "Waxing Crescent",
                        "notes": "Legacy catch",
                    }
                ],
            }
        ],
    }


def _sample_v21_bundle() -> dict:
    bundle = _sample_v20_bundle()
    bundle["format_version"] = CURRENT_FORMAT_VERSION
    bundle["lake_locations"] = [
        {"lake": "  Pit 2 ", "latitude": 52.0406, "longitude": -0.7594},
    ]
    bundle["sessions"][0]["catches"][0].update(
        {
            "bait": "  Cell Boilie ",
            "rig": "Ronnie Rig ",
            "air_pressure_hpa": 1011.2,
            "pressure_trend": "Falling",
            "wind_direction": "SW",
            "wind_speed_mph": 12.4,
            "temperature_c": 14.5,
            "photo_key": "live/catches/fish1.webp",
            "moonrise_at": "2026-05-10T20:10:00Z",
            "moonset_at": "2026-05-11T06:25:00Z",
        }
    )
    return bundle


def test_prepare_v20_bundle_backwards_compatible_defaults() -> None:
    prepared = prepare_import_bundle(_sample_v20_bundle())
    assert prepared.errors == []
    assert prepared.format_version == "2.0"
    assert prepared.lake_locations == []

    catch = prepared.sessions[0]["catches"][0]
    for field_name in (
        "bait",
        "rig",
        "air_pressure_hpa",
        "pressure_trend",
        "wind_direction",
        "wind_speed_mph",
        "temperature_c",
        "photo_key",
        "moonrise_at",
        "moonset_at",
    ):
        assert catch[field_name] is None


def test_prepare_v21_bundle_preserves_all_v21_fields_and_lake_locations() -> None:
    prepared = prepare_import_bundle(_sample_v21_bundle())
    assert prepared.errors == []
    assert prepared.format_version == "2.1"
    assert prepared.lake_locations == [
        {"lake": "Pit 2", "latitude": pytest.approx(52.0406), "longitude": pytest.approx(-0.7594)}
    ]

    catch = prepared.sessions[0]["catches"][0]
    assert catch["bait"] == "Cell Boilie"
    assert catch["rig"] == "Ronnie Rig"
    assert catch["air_pressure_hpa"] == pytest.approx(1011.2)
    assert catch["pressure_trend"] == "Falling"
    assert catch["wind_direction"] == "SW"
    assert catch["wind_speed_mph"] == pytest.approx(12.4)
    assert catch["temperature_c"] == pytest.approx(14.5)
    assert catch["photo_key"] == "live/catches/fish1.webp"
    assert catch["moonrise_at"] == "2026-05-10T20:10:00Z"
    assert catch["moonset_at"] == "2026-05-11T06:25:00Z"


def test_prepare_v21_rejects_invalid_v21_fields_and_locations() -> None:
    bundle = _sample_v21_bundle()
    bundle["lake_locations"] = [
        {"lake": "", "latitude": 120.0, "longitude": -200.0},
    ]
    bundle["sessions"][0]["catches"][0].update(
        {
            "air_pressure_hpa": "not-a-number",
            "pressure_trend": "Crashing",
            "wind_speed_mph": -5,
            "moonrise_at": "not-an-iso-time",
            "moonset_at": "2026-99-99T99:99",
        }
    )

    prepared = prepare_import_bundle(bundle)
    joined = "\n".join(prepared.errors)
    assert "air_pressure_hpa" in joined
    assert "pressure_trend" in joined
    assert "wind_speed_mph" in joined
    assert "moonrise_at" in joined
    assert "moonset_at" in joined
    assert "latitude" in joined
    assert "longitude" in joined


def test_unsupported_format_version_rejected() -> None:
    bundle = _sample_v21_bundle()
    bundle["format_version"] = "3.0"
    prepared = prepare_import_bundle(bundle)
    assert any("Unsupported format_version" in err for err in prepared.errors)


def test_four_field_duplicate_match_key_unchanged_in_v21() -> None:
    v20_catch = _sample_v20_bundle()["sessions"][0]["catches"][0]
    v21_catch = _sample_v21_bundle()["sessions"][0]["catches"][0]
    assert make_catch_match_key(v20_catch) == make_catch_match_key(v21_catch)


def test_v21_import_and_export_round_trip(tmp_path: Path) -> None:
    db_path = tmp_path / "roundtrip_v21.db"
    report = import_v2_bundle(_sample_v21_bundle(), mode="replace", db_path=db_path)

    assert report.sessions_inserted == 1
    assert report.catches_inserted == 1
    assert report.lake_locations_upserted == 1

    exported = export_v2_bundle(db_path=db_path)
    assert exported["format_version"] == "2.1"
    assert exported["lake_locations"] == [
        {"lake": "Pit 2", "latitude": pytest.approx(52.0406), "longitude": pytest.approx(-0.7594)}
    ]
    exported_catch = exported["sessions"][0]["catches"][0]
    assert exported_catch["bait"] == "Cell Boilie"
    assert exported_catch["rig"] == "Ronnie Rig"
    assert exported_catch["air_pressure_hpa"] == pytest.approx(1011.2)
    assert exported_catch["pressure_trend"] == "Falling"
    assert exported_catch["wind_direction"] == "SW"
    assert exported_catch["wind_speed_mph"] == pytest.approx(12.4)
    assert exported_catch["temperature_c"] == pytest.approx(14.5)
    assert exported_catch["photo_key"] == "live/catches/fish1.webp"
    assert exported_catch["moonrise_at"] == "2026-05-10T20:10:00Z"
    assert exported_catch["moonset_at"] == "2026-05-11T06:25:00Z"


def test_v20_legacy_bundle_imports_cleanly_and_exports_as_v21(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_import.db"
    init_db(db_path)

    report = import_v2_bundle(_sample_v20_bundle(), mode="replace", db_path=db_path)
    assert report.catches_inserted == 1
    assert report.lake_locations_upserted == 0

    catches = query_catches(db_path=db_path)
    assert len(catches) == 1
    assert catches[0]["bait"] is None
    assert catches[0]["moonrise_at"] is None

    exported = export_v2_bundle(db_path=db_path)
    assert exported["format_version"] == "2.1"
    assert exported["lake_locations"] == []
    assert exported["sessions"][0]["catches"][0]["bait"] is None


def test_append_mode_deduplicates_v21_against_v20_and_filtered_export_scopes_locations(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "append_scope.db"

    # Import v2.0 bundle first
    import_v2_bundle(_sample_v20_bundle(), mode="replace", db_path=db_path)

    # Append v2.1 bundle containing the same catch (different bait/rig) + a second lake location
    v21 = _sample_v21_bundle()
    v21["lake_locations"].append(
        {"lake": "Willow Lake", "latitude": 52.1000, "longitude": -0.8000}
    )
    append_report = import_v2_bundle(v21, mode="append", db_path=db_path)

    # Existing 4-field duplicate key must skip the duplicate catch while upserting lake_locations
    assert append_report.catches_skipped == 1
    assert append_report.catches_inserted == 0
    assert append_report.lake_locations_upserted == 2
    assert len(get_all_lake_locations(db_path=db_path)) == 2

    # Filtered export for Pit 2 should include only Pit 2's location
    pit2_export = export_v2_bundle(lake_name="Pit 2", db_path=db_path)
    assert [loc["lake"] for loc in pit2_export["lake_locations"]] == ["Pit 2"]