from __future__ import annotations

from pathlib import Path
import sqlite3
import tempfile
import unittest

from src.database.transfer_db import (
    export_v2_bundle,
    import_v2_bundle,
    preview_import_bundle,
)


class TestTransferStep2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_fishing.db"

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _bundle(
        self,
        session_id: str = "sess_001",
        lake: str = "Pit 2",
        weight_g: int = 15195,
    ) -> dict:
        return {
            "format_version": "2.0",
            "exported_at": "2026-11-30T20:00:00Z",
            "source": "step2_test",
            "sessions": [
                {
                    "temp_session_id": session_id,
                    "lake_name": lake,
                    "start_time": "2025-04-09T09:00:00",
                    "end_time": "2025-04-11T11:00:00",
                    "notes": "Season: SEASON 25/26 | Test session note",
                    "swim_stints": [
                        {
                            "temp_stint_id": f"{session_id}_stint_01",
                            "swim_name": "Posh",
                            "started_at": "2025-04-09T09:00:00",
                            "ended_at": "2025-04-11T11:00:00",
                        }
                    ],
                    "catches": [
                        {
                            "temp_stint_id": f"{session_id}_stint_01",
                            "lake_name": lake,
                            "swim_name": "Posh",
                            "carp_type": "Mirror",
                            "rod": "Left",
                            "weight_grams": weight_g,
                            "caught_at": "2025-04-10T05:10:00",
                            "moon_illumination_pct": 0.0,
                            "moon_phase": "Unknown",
                            "description": "0510 Lh Mirror",
                            "notes": "Krill wafter",
                        }
                    ],
                }
            ],
        }

    def test_replace_mode_resets_existing_rows_and_backfills_moon(self) -> None:
        import_v2_bundle(
            self._bundle(session_id="sess_old", lake="Dovecote", weight_g=10000),
            mode="replace",
            db_path=self.db_path,
        )
        report = import_v2_bundle(
            self._bundle(session_id="sess_new", lake="Pit 2", weight_g=15195),
            mode="replace",
            db_path=self.db_path,
        )

        self.assertEqual(report.sessions_inserted, 1)
        self.assertEqual(report.catches_inserted, 1)
        self.assertEqual(report.moon_backfilled_count, 1)

        conn = sqlite3.connect(self.db_path)
        try:
            sessions = conn.execute("SELECT lake_name FROM sessions").fetchall()
            catches = conn.execute(
                "SELECT lake_name, weight_grams, moon_phase FROM catches"
            ).fetchall()
        finally:
            conn.close()

        self.assertEqual([r[0] for r in sessions], ["Pit 2"])
        self.assertEqual(len(catches), 1)
        self.assertEqual(catches[0][1], 15195)
        self.assertNotEqual(catches[0][2], "Unknown")

    def test_append_flags_four_field_match_and_respects_deflagging(self) -> None:
        first_bundle = self._bundle()
        import_v2_bundle(first_bundle, mode="replace", db_path=self.db_path)

        # Second bundle has same (caught_at, weight_grams, carp_type, rod) plus a distinct catch
        second_bundle = self._bundle()
        second_bundle["sessions"][0]["catches"].append(
            {
                "temp_stint_id": "sess_001_stint_01",
                "lake_name": "Pit 2",
                "swim_name": "Posh",
                "carp_type": "Common",
                "rod": "Right",
                "weight_grams": 12000,
                "caught_at": "2025-04-10T08:00:00",
                "moon_illumination_pct": 0.0,
                "moon_phase": "Unknown",
                "description": "Distinct catch",
                "notes": "",
            }
        )

        preview = preview_import_bundle(second_bundle, mode="append", db_path=self.db_path)
        self.assertEqual(len(preview.flagged_matches), 1)
        flagged_ref = preview.flagged_matches[0].catch_ref

        # Without deflagging: matching catch skipped, distinct catch inserted, existing session/stint reused
        rep_skip = import_v2_bundle(
            second_bundle,
            mode="append",
            deflagged_catch_refs=set(),
            db_path=self.db_path,
        )
        self.assertEqual(rep_skip.catches_skipped, 1)
        self.assertEqual(rep_skip.catches_inserted, 1)
        self.assertEqual(rep_skip.sessions_reused, 1)

        # Reset to first_bundle and import second_bundle with the match deflagged
        import_v2_bundle(first_bundle, mode="replace", db_path=self.db_path)
        rep_deflag = import_v2_bundle(
            second_bundle,
            mode="append",
            deflagged_catch_refs={flagged_ref},
            db_path=self.db_path,
        )
        self.assertEqual(rep_deflag.deflagged_imported, 1)
        self.assertEqual(rep_deflag.catches_inserted, 2)

    def test_filtered_export_and_round_trip_reimport(self) -> None:
        pit2_bundle = self._bundle(session_id="sess_pit2", lake="Pit 2", weight_g=15195)
        dovecote_bundle = self._bundle(
            session_id="sess_dov", lake="Dovecote", weight_g=18144
        )
        dovecote_bundle["sessions"][0]["start_time"] = "2025-10-31T08:00:00"
        dovecote_bundle["sessions"][0]["end_time"] = "2025-10-31T12:00:00"
        dovecote_bundle["sessions"][0]["swim_stints"][0]["started_at"] = (
            "2025-10-31T08:00:00"
        )
        dovecote_bundle["sessions"][0]["swim_stints"][0]["ended_at"] = (
            "2025-10-31T12:00:00"
        )
        dovecote_bundle["sessions"][0]["catches"][0]["caught_at"] = (
            "2025-10-31T10:00:00"
        )

        import_v2_bundle(pit2_bundle, mode="replace", db_path=self.db_path)
        import_v2_bundle(dovecote_bundle, mode="append", db_path=self.db_path)

        filtered = export_v2_bundle(lake_name="Dovecote", db_path=self.db_path)
        self.assertEqual(filtered["format_version"], "2.0")
        self.assertEqual(len(filtered["sessions"]), 1)
        self.assertEqual(filtered["sessions"][0]["lake_name"], "Dovecote")
        self.assertEqual(filtered["sessions"][0]["catches"][0]["weight_grams"], 18144)
        self.assertEqual(
            filtered["sessions"][0]["notes"],
            "Season: SEASON 25/26 | Test session note",
        )

        # Round-trip reimport into fresh DB
        roundtrip_db = Path(self.tmp_dir.name) / "roundtrip.db"
        rt_report = import_v2_bundle(filtered, mode="replace", db_path=roundtrip_db)
        self.assertEqual(rt_report.sessions_inserted, 1)
        self.assertEqual(rt_report.catches_inserted, 1)


if __name__ == "__main__":
    unittest.main()