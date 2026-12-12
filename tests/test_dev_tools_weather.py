from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.database.db import get_lake_location, init_db
from src.ui.dev_tools_page import (
    DEV_TOOLS_SECTIONS,
    can_run_weather_backfill,
    format_backfill_summary,
    save_lake_location_from_postcode,
    save_lake_location_manual,
)
from src.utils.weather import BackfillReport


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_lakes_weather_section_registered_in_dev_tools() -> None:
    labels = [label for label, _ in DEV_TOOLS_SECTIONS]
    assert "Lakes & Weather" in labels


def test_can_run_weather_backfill_disabled_in_demo_mode() -> None:
    assert can_run_weather_backfill(is_demo_mode=True) is False
    assert can_run_weather_backfill(is_demo_mode=False) is True


def test_save_lake_location_from_postcode_and_manual(tmp_path: Path) -> None:
    db_path = tmp_path / "dev_tools_locs.db"
    init_db(db_path)

    def fake_opener(req: Any, timeout: float = 0.0) -> _FakeResponse:
        return _FakeResponse(
            {
                "status": 200,
                "result": {
                    "outcode": "MK7",
                    "latitude": 52.02491,
                    "longitude": -0.71042,
                },
            }
        )

    saved_pc = save_lake_location_from_postcode(
        "Pit 2",
        "MK7",
        db_path=db_path,
        opener=fake_opener,
    )
    assert saved_pc == {"lake": "Pit 2", "latitude": 52.02, "longitude": -0.71}
    assert get_lake_location("Pit 2", db_path=db_path) == saved_pc

    saved_manual = save_lake_location_manual(
        "Willow Pool",
        51.88912,
        -0.44188,
        db_path=db_path,
    )
    assert saved_manual == {"lake": "Willow Pool", "latitude": 51.89, "longitude": -0.44}

    with pytest.raises(ValueError, match="lake name"):
        save_lake_location_from_postcode("   ", "MK7", db_path=db_path, opener=fake_opener)
    with pytest.raises(ValueError, match="lake name"):
        save_lake_location_manual("", 52.0, -0.7, db_path=db_path)


def test_format_backfill_summary_variants() -> None:
    assert "already have weather" in format_backfill_summary(BackfillReport())

    summary = format_backfill_summary(
        BackfillReport(
            total_candidates=5,
            weather_updated=3,
            moon_updated=4,
            failed_weather=1,
            skipped_no_location=1,
            unconfigured_lakes=("Mystery Lake",),
            api_calls=1,
        )
    )
    assert "3 catch(es)" in summary
    assert "4 catch(es)" in summary
    assert "1 weather lookup(s) failed" in summary
    assert "Mystery Lake" in summary