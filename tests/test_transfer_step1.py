from __future__ import annotations

import json
import unittest
from pathlib import Path

from src.utils.transfer import make_catch_match_key, prepare_import_bundle


class TestTransferStep1(unittest.TestCase):
    def _sample_bundle(self) -> dict:
        return {
            "format_version": "2.0",
            "exported_at": "2026-11-30T19:00:00Z",
            "source": "unit_test",
            "sessions": [
                {
                    "temp_session_id": "sess_001",
                    "lake_name": "Pit 2",
                    "start_time": "2020-03-09T09:00:00",
                    "end_time": "2020-03-10T10:00:00",
                    "notes": "Season: Season 2020-21",
                    "swim_stints": [
                        {
                            "temp_stint_id": "sess_001_stint_01",
                            "swim_name": "Point",
                            "started_at": "2020-03-09T09:00:00",
                            "ended_at": "2020-03-10T10:00:00",
                        }
                    ],
                    "catches": [
                        {
                            "temp_stint_id": "sess_001_stint_01",
                            "lake_name": "Pit 2",
                            "swim_name": "Point",
                            "carp_type": "Common",
                            "rod": "Middle",
                            "weight_grams": 15195,
                            "caught_at": "2020-03-09T09:30:00",
                            "moon_illumination_pct": 0.0,
                            "moon_phase": "Unknown",
                            "description": "0930 md Common 33.8",
                            "notes": "Parsed decimal 33.8",
                        }
                    ],
                }
            ],
        }

    def test_valid_bundle_backfills_unknown_moon(self) -> None:
        prepared = prepare_import_bundle(self._sample_bundle())
        self.assertEqual(prepared.errors, [])
        self.assertEqual(prepared.moon_backfilled_count, 1)

        catch = prepared.sessions[0]["catches"][0]
        self.assertNotEqual(catch["moon_phase"], "Unknown")
        self.assertGreater(catch["moon_illumination_pct"], 0.0)
        self.assertLessEqual(catch["moon_illumination_pct"], 100.0)

    def test_preserves_existing_valid_moon_data(self) -> None:
        bundle = self._sample_bundle()
        catch = bundle["sessions"][0]["catches"][0]
        catch["moon_illumination_pct"] = 42.5
        catch["moon_phase"] = "First Quarter"

        prepared = prepare_import_bundle(bundle)
        self.assertEqual(prepared.errors, [])
        self.assertEqual(prepared.moon_backfilled_count, 0)
        out_catch = prepared.sessions[0]["catches"][0]
        self.assertEqual(out_catch["moon_illumination_pct"], 42.5)
        self.assertEqual(out_catch["moon_phase"], "First Quarter")

    def test_flags_inverted_stint_and_unknown_swim_anomalies(self) -> None:
        bundle = self._sample_bundle()
        bundle["sessions"][0]["swim_stints"] = [
            {
                "temp_stint_id": "sess_055_stint_02",
                "swim_name": "Unknown Swim",
                "started_at": "2026-10-01T16:00:00",
                "ended_at": "2026-10-01T12:30:00",
            }
        ]
        bundle["sessions"][0]["catches"][0]["temp_stint_id"] = "sess_055_stint_02"
        prepared = prepare_import_bundle(bundle)
        self.assertEqual(prepared.errors, [])

        flag_fields = {(a.entity_type, a.field_name) for a in prepared.anomalies}
        self.assertIn(("stint", "swim_name"), flag_fields)
        self.assertIn(("stint", "ended_at"), flag_fields)
        self.assertIn(("catch", "caught_at"), flag_fields)

    def test_catch_match_key_uses_four_required_fields(self) -> None:
        c1 = {
            "caught_at": "2020-03-09T09:30:00",
            "weight_grams": 15195,
            "carp_type": "Common",
            "rod": "Middle",
            "description": "First note",
        }
        c2 = {
            "caught_at": "2020-03-09T09:30:00",
            "weight_grams": 15195,
            "carp_type": "Common",
            "rod": "Middle",
            "description": "Different description",
        }
        c3 = {**c1, "rod": "Left"}

        self.assertEqual(make_catch_match_key(c1), make_catch_match_key(c2))
        self.assertNotEqual(make_catch_match_key(c1), make_catch_match_key(c3))

    def test_rejects_invalid_schema_and_constraints(self) -> None:
        bad_version = {"format_version": "1.0", "sessions": []}
        res_version = prepare_import_bundle(bad_version)
        self.assertTrue(any("format_version" in err for err in res_version.errors))

        bad_catch = self._sample_bundle()
        bad_catch["sessions"][0]["catches"][0]["carp_type"] = "Tench"
        bad_catch["sessions"][0]["catches"][0]["rod"] = "Spare"
        bad_catch["sessions"][0]["catches"][0]["weight_grams"] = -50
        res_catch = prepare_import_bundle(bad_catch)
        self.assertEqual(len(res_catch.errors), 3)

    def test_optional_real_legacy_bundle_if_present(self) -> None:
        legacy_path = Path("scripts/etl/output/pit2_legacy_import_v2.json")
        if not legacy_path.exists():
            self.skipTest("Local ETL JSON bundle not present on disk")

        payload = json.loads(legacy_path.read_text(encoding="utf-8"))
        prepared = prepare_import_bundle(payload)
        self.assertEqual(prepared.errors, [])
        self.assertEqual(len(prepared.sessions), 59)
        self.assertEqual(prepared.moon_backfilled_count, 47)
        self.assertGreater(len(prepared.anomalies), 0)


if __name__ == "__main__":
    unittest.main()