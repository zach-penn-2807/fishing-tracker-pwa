from __future__ import annotations

import unittest

from scripts.etl.step1_normalize import normalize_text
from scripts.etl.step2_segment import segment_lines
from scripts.etl.step3_parse_catches import parse_session_catches
from scripts.etl.step4_export_bundle import validate_and_build_bundle
from src.utils.transfer import prepare_import_bundle


class TestEtlStep4Export(unittest.TestCase):
    def test_exports_native_v21_bundle_passing_transfer_validation(self) -> None:
        raw_notes = (
            "Season 2020-21\n"
            "9-10th March 0700-1500 m.99%\n"
            "Point\n"
            "0930 md Common 33.8\n"
            "Fixed, Short rig on S2t hr. +pva bag\n\n"
            "Season 26/27\n"
            "23-25/4/26 0800-\n"
            "Reeds 0800-1800\n"
            "Point 1900-\n"
            "0715 Rh Mirror 22-6 krill waft 🐷 rig\n"
        )
        cleaned_text, _ = normalize_text(raw_notes)
        segmented = segment_lines(cleaned_text.splitlines())

        parsed_sessions = []
        for sess in segmented:
            catches, _, _ = parse_session_catches(sess)
            parsed_sessions.append({**sess, "catches": catches})

        bundle, quarantine, stats = validate_and_build_bundle(
            {"sessions": parsed_sessions, "excluded_items": []}
        )

        self.assertEqual(bundle["format_version"], "2.1")
        self.assertEqual(bundle["lake_locations"], [])
        self.assertEqual(stats["exported_sessions"], 2)
        self.assertEqual(stats["exported_catches"], 2)
        self.assertEqual(stats["baits_populated"], 2)
        self.assertEqual(stats["rigs_populated"], 2)
        self.assertEqual(quarantine["quarantined_catches"], [])

        # Every catch carries all 10 v2.1 fields with automated fields set to None
        first_catch = bundle["sessions"][0]["catches"][0]
        self.assertEqual(first_catch["bait"], "Squid Tutti Wafter")
        self.assertEqual(first_catch["rig"], "Fixed Short Rig")
        for auto_field in (
            "air_pressure_hpa",
            "pressure_trend",
            "wind_direction",
            "wind_speed_mph",
            "temperature_c",
            "photo_key",
            "moonrise_at",
            "moonset_at",
        ):
            self.assertIsNone(first_catch[auto_field])

        # Validate directly against the app's v2.1 transfer validator
        prepared = prepare_import_bundle(bundle)
        self.assertEqual(prepared.errors, [])
        self.assertEqual(prepared.anomalies, [])
        self.assertEqual(prepared.moon_backfilled_count, 0)

    def test_quarantines_invalid_catch_records(self) -> None:
        step3_data = {
            "sessions": [
                {
                    "temp_session_id": "sess_001",
                    "lake_name": "Pit 2",
                    "start_time": "2026-04-01T08:00:00",
                    "end_time": "2026-04-02T12:00:00",
                    "notes": "",
                    "swim_stints": [
                        {
                            "temp_stint_id": "sess_001_stint_01",
                            "swim_name": "Point",
                            "started_at": "2026-04-01T08:00:00",
                            "ended_at": "2026-04-02T12:00:00",
                        }
                    ],
                    "catches": [
                        {
                            "temp_stint_id": "bad_stint",
                            "carp_type": "Tench",
                            "rod": "Spare",
                            "weight_grams": -10,
                            "caught_at": "not-a-date",
                        }
                    ],
                }
            ],
            "excluded_items": [],
        }

        bundle, quarantine, stats = validate_and_build_bundle(step3_data)
        self.assertEqual(stats["exported_catches"], 0)
        self.assertEqual(stats["quarantined_catches"], 1)
        self.assertEqual(len(quarantine["quarantined_catches"]), 1)
        self.assertEqual(bundle["sessions"][0]["catches"], [])


if __name__ == "__main__":
    unittest.main()