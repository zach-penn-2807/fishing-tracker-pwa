"""Unit tests verifying v2.1 schema coverage in the randomised demo seeder."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.database.db import (
    get_all_lake_locations,
    get_known_baits,
    get_known_rigs,
    query_catches,
)
from src.utils.seeder import (
    _DEMO_BAITS,
    _DEMO_RIGS,
    _PRESSURE_TRENDS,
    _WIND_DIRECTIONS,
    generate_demo_bundle,
    seed_test_database,
)
from src.utils.transfer import CURRENT_FORMAT_VERSION, parse_iso_timestamp, prepare_import_bundle


def test_generate_demo_bundle_emits_valid_v21_payload() -> None:
    fixed_now = datetime(2026, 12, 7, 12, 0)
    bundle = generate_demo_bundle(session_count=6, rng_seed=42, now=fixed_now)

    assert bundle["format_version"] == CURRENT_FORMAT_VERSION
    assert len(bundle["lake_locations"]) == 3

    prepared = prepare_import_bundle(bundle)
    assert prepared.errors == []
    assert prepared.anomalies == []

    all_catches = [
        catch
        for sess in bundle["sessions"]
        for catch in sess["catches"]
    ]
    assert len(all_catches) > 0

    for catch in all_catches:
        assert catch["bait"] in _DEMO_BAITS
        assert catch["rig"] in _DEMO_RIGS
        assert 992.0 <= catch["air_pressure_hpa"] <= 1032.0
        assert catch["pressure_trend"] in _PRESSURE_TRENDS
        assert catch["wind_direction"] in _WIND_DIRECTIONS
        assert 2.0 <= catch["wind_speed_mph"] <= 22.0
        assert 6.0 <= catch["temperature_c"] <= 24.0
        assert catch["photo_key"] is None
        assert parse_iso_timestamp(catch["moonrise_at"]) is not None
        assert parse_iso_timestamp(catch["moonset_at"]) is not None


def test_seed_test_database_populates_v21_baits_rigs_and_lake_locations(tmp_path: Path) -> None:
    test_db = tmp_path / "fishing_test.db"
    live_db = tmp_path / "fishing_live.db"

    report = seed_test_database(
        db_path=test_db,
        live_db_path=live_db,
        session_count=5,
        rng_seed=99,
    )

    assert report.sessions_inserted == 5
    assert report.catches_inserted > 0
    assert report.lake_locations_upserted == 3

    assert len(get_known_baits(db_path=test_db)) > 0
    assert len(get_known_rigs(db_path=test_db)) > 0
    assert len(get_all_lake_locations(db_path=test_db)) == 3

    catches = query_catches(db_path=test_db)
    assert all(c["bait"] is not None for c in catches)
    assert all(c["rig"] is not None for c in catches)
    assert all(c["air_pressure_hpa"] is not None for c in catches)
    assert all(c["moonrise_at"] is not None for c in catches)
    assert all(c["moonset_at"] is not None for c in catches)