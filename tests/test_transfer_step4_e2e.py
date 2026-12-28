from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.database.transfer_db import (
    export_v2_bundle_json,
    import_v2_bundle,
    preview_import_bundle,
)
from src.services.transfer_service import apply_anomaly_edits, resolve_deflagged_refs


class TestTransferStep4E2E(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "e2e_fishing.db"

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _multi_session_bundle(self) -> dict:
        return {
            "format_version": "2.0",
            "exported_at": "2026-11-30T22:00:00Z",
            "source": "e2e_test_bundle",
            "sessions": [
                {
                    "temp_session_id": "sess_055",
                    "lake_name": "Pit 2",
                    "start_time": "2026-10-01T01:00:00",
                    "end_time": "2026-10-03T03:00:00",
                    "notes": "Season: Season 26/27 | Session note A",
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
                            "description": "Big scaly carp",
                            "notes": "Krill wafter + stringer",
                        }
                    ],
                },
                {
                    "temp_session_id": "sess_056",
                    "lake_name": "Dovecote",
                    "start_time": "2026-10-22T22:00:00",
                    "end_time": "2026-10-24T12:00:00",
                    "notes": "Season: Season 26/27 | Dovecote session",
                    "swim_stints": [
                        {
                            "temp_stint_id": "sess_056_stint_01",
                            "swim_name": "Motorway Swim",
                            "started_at": "2026-10-22T22:00:00",
                            "ended_at": "2026-10-24T12:00:00",
                        }
                    ],
                    "catches": [
                        {
                            "temp_stint_id": "sess_056_stint_01",
                            "lake_name": "Dovecote",
                            "swim_name": "Motorway Swim",
                            "carp_type": "Common",
                            "rod": "Middle",
                            "weight_grams": 16216,
                            "caught_at": "2026-10-23T04:15:00",
                            "moon_illumination_pct": 0.0,
                            "moon_phase": "Unknown",
                            "description": "Night common",
                            "notes": "Pop-up rig",
                        }
                    ],
                },
            ],
        }

    def test_full_edit_import_append_deflag_and_filtered_roundtrip(self) -> None:
        raw_bundle = self._multi_session_bundle()

        # 1. Preview & fix anomalies before initial replace import
        pre = preview_import_bundle(raw_bundle, mode="replace", db_path=self.db_path)
        self.assertGreater(len(pre.prepared.anomalies), 0)

        fixed_bundle = apply_anomaly_edits(
            raw_bundle,
            edits={
                ("stint", "sess_055_stint_02", "swim_name"): "Creek",
                ("stint", "sess_055_stint_02", "ended_at"): "2026-10-02T12:30:00",
                ("catch", "sess_055_catch_01", "swim_name"): "Creek",
            },
        )
        post_fix_pre = preview_import_bundle(
            fixed_bundle, mode="replace", db_path=self.db_path
        )
        self.assertEqual(post_fix_pre.prepared.errors, [])
        self.assertEqual(post_fix_pre.prepared.anomalies, [])

        rep1 = import_v2_bundle(fixed_bundle, mode="replace", db_path=self.db_path)
        self.assertEqual(rep1.sessions_inserted, 2)
        self.assertEqual(rep1.catches_inserted, 2)
        self.assertEqual(rep1.moon_backfilled_count, 2)

        # 2. Re-import same bundle in append mode: both catches flagged; deflag one catch
        append_pre = preview_import_bundle(
            fixed_bundle, mode="append", db_path=self.db_path
        )
        self.assertEqual(len(append_pre.flagged_matches), 2)

        deflagged = resolve_deflagged_refs(
            {
                "sess_055_catch_01": False,  # deflagged -> import again
                "sess_056_catch_01": True,  # kept checked -> skip duplicate
            }
        )
        rep2 = import_v2_bundle(
            fixed_bundle,
            mode="append",
            deflagged_catch_refs=deflagged,
            db_path=self.db_path,
        )
        self.assertEqual(rep2.deflagged_imported, 1)
        self.assertEqual(rep2.catches_skipped, 1)
        self.assertEqual(rep2.catches_inserted, 1)

        # 3. Export filtered bundle for Pit 2 and re-import into a brand-new DB
        exported_json = export_v2_bundle_json(lake_name="Pit 2", db_path=self.db_path)
        exported_obj = json.loads(exported_json)
        self.assertEqual(exported_obj["format_version"], "2.1")
        self.assertEqual(len(exported_obj["sessions"]), 1)
        self.assertEqual(exported_obj["sessions"][0]["lake_name"], "Pit 2")
        self.assertEqual(len(exported_obj["sessions"][0]["catches"]), 2)
        self.assertEqual(
            exported_obj["sessions"][0]["catches"][0]["notes"],
            "Krill wafter + stringer",
        )

        clean_db = Path(self.tmp_dir.name) / "clean_roundtrip.db"
        rep3 = import_v2_bundle(exported_obj, mode="replace", db_path=clean_db)
        self.assertEqual(rep3.sessions_inserted, 1)
        self.assertEqual(rep3.catches_inserted, 2)

        conn = sqlite3.connect(clean_db)
        try:
            rows = conn.execute(
                "SELECT carp_type, rod, weight_grams, moon_phase, notes FROM catches ORDER BY id ASC"
            ).fetchall()
        finally:
            conn.close()

        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row[0], "Mirror")
            self.assertEqual(row[1], "Right")
            self.assertEqual(row[2], 14175)
            self.assertNotEqual(row[3], "Unknown")
            self.assertEqual(row[4], "Krill wafter + stringer")

    def test_optional_legacy_pit2_bundle_e2e_if_present(self) -> None:
        legacy_path = Path("scripts/etl/output/pit2_legacy_import_v2.json")
        if not legacy_path.exists():
            self.skipTest("Local ETL JSON bundle not present on disk")

        payload = json.loads(legacy_path.read_text(encoding="utf-8"))
        report = import_v2_bundle(payload, mode="replace", db_path=self.db_path)
        self.assertEqual(report.sessions_inserted, 59)
        self.assertEqual(report.catches_inserted, 47)
        self.assertEqual(report.moon_backfilled_count, 47)


if __name__ == "__main__":
    unittest.main()