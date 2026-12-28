from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.database.transfer_db import (
    export_v2_bundle_json,
    import_v2_bundle,
    preview_import_bundle,
)
from src.services.transfer_service import apply_anomaly_edits, resolve_deflagged_refs


class TestTransferStep3(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "step3_fishing.db"

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _bundle_with_anomalies(self) -> dict:
        return {
            "format_version": "2.0",
            "exported_at": "2026-11-30T21:00:00Z",
            "source": "step3_test",
            "sessions": [
                {
                    "temp_session_id": "sess_055",
                    "lake_name": "Pit 2",
                    "start_time": "2026-10-01T01:00:00",
                    "end_time": "2026-10-03T03:00:00",
                    "notes": "Season: Season 26/27",
                    "swim_stints": [
                        {
                            "temp_stint_id": "sess_055_stint_02",
                            "swim_name": "Unknown Swim",
                            "started_at": "2026-10-01T16:00:00",
                            "ended_at": "2026-10-01T12:30:00",
                        }
                    ],
                    "catches": [
                        {
                            "temp_stint_id": "sess_055_stint_02",
                            "lake_name": "Pit 2",
                            "swim_name": "Unknown Swim",
                            "carp_type": "Mirror",
                            "rod": "Right",
                            "weight_grams": 14175,
                            "caught_at": "2026-10-01T18:00:00",
                            "moon_illumination_pct": 0.0,
                            "moon_phase": "Unknown",
                            "description": "Test carp",
                            "notes": "Krill wafter",
                        }
                    ],
                }
            ],
        }

    def test_inline_anomaly_edits_resolve_flags_before_import(self) -> None:
        raw = self._bundle_with_anomalies()
        initial_preview = preview_import_bundle(raw, mode="replace", db_path=self.db_path)
        self.assertGreaterEqual(len(initial_preview.prepared.anomalies), 3)

        edited = apply_anomaly_edits(
            raw,
            edits={
                ("stint", "sess_055_stint_02", "swim_name"): "Creek",
                ("stint", "sess_055_stint_02", "ended_at"): "2026-10-02T12:30:00",
                ("catch", "sess_055_catch_01", "swim_name"): "Creek",
            },
        )
        revalidated = preview_import_bundle(edited, mode="replace", db_path=self.db_path)
        self.assertEqual(revalidated.prepared.errors, [])
        self.assertEqual(revalidated.prepared.anomalies, [])

        report = import_v2_bundle(edited, mode="replace", db_path=self.db_path)
        self.assertEqual(report.sessions_inserted, 1)
        self.assertEqual(report.catches_inserted, 1)

    def test_deflag_checkbox_resolution_drives_append_override(self) -> None:
        bundle = self._bundle_with_anomalies()
        bundle["sessions"][0]["swim_stints"][0]["swim_name"] = "Creek"
        bundle["sessions"][0]["swim_stints"][0]["ended_at"] = "2026-10-02T12:30:00"
        bundle["sessions"][0]["catches"][0]["swim_name"] = "Creek"

        import_v2_bundle(bundle, mode="replace", db_path=self.db_path)

        # Unchecked (False) means user deflagged the match to force import
        deflagged = resolve_deflagged_refs({"sess_055_catch_01": False})
        self.assertEqual(deflagged, {"sess_055_catch_01"})

        report = import_v2_bundle(
            bundle,
            mode="append",
            deflagged_catch_refs=deflagged,
            db_path=self.db_path,
        )
        self.assertEqual(report.deflagged_imported, 1)
        self.assertEqual(report.catches_inserted, 1)

    def test_filtered_export_json_download_payload_is_valid_v2(self) -> None:
        bundle = self._bundle_with_anomalies()
        bundle["sessions"][0]["swim_stints"][0]["swim_name"] = "Creek"
        bundle["sessions"][0]["swim_stints"][0]["ended_at"] = "2026-10-02T12:30:00"
        bundle["sessions"][0]["catches"][0]["swim_name"] = "Creek"

        import_v2_bundle(bundle, mode="replace", db_path=self.db_path)

        json_payload = export_v2_bundle_json(
            lake_name="Pit 2",
            from_dt="2026-09-01T00:00:00",
            to_dt="2026-11-01T00:00:00",
            db_path=self.db_path,
        )
        parsed = json.loads(json_payload)
        self.assertEqual(parsed["format_version"], "2.1")
        self.assertEqual(len(parsed["sessions"]), 1)
        self.assertEqual(parsed["sessions"][0]["catches"][0]["notes"], "Krill wafter")


if __name__ == "__main__":
    unittest.main()