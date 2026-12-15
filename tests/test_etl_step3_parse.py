from __future__ import annotations

import unittest

from scripts.etl.step3_parse_catches import (
    compute_moon,
    extract_tackle,
    parse_session_catches,
)


class TestEtlStep3Parse(unittest.TestCase):
    def test_compute_moon_uses_real_astronomy(self) -> None:
        pct, phase = compute_moon("2020-03-09T09:30:00")
        self.assertGreater(pct, 95.0)
        self.assertEqual(phase, "Full Moon")

    def test_extract_tackle_glossary_and_separate_colors(self) -> None:
        self.assertEqual(
            extract_tackle("Fixed, Short rig on S2t hr. +pva bag"),
            ("Squid Tutti Wafter", "Fixed Short Rig"),
        )
        self.assertEqual(
            extract_tackle("10.00 Lh Common 38lb-8oz s2t pop-up /chod"),
            ("Squid Tutti Pop-Up", "Chod Rig"),
        )
        self.assertEqual(
            extract_tackle("1825 Rh Mirror 38lb 8oz pink s2t chod"),
            ("Pink Squid Tutti", "Chod Rig"),
        )
        self.assertEqual(
            extract_tackle("1200 Lh Croxley fully scaled 13lb white S2t pup chod"),
            ("White Squid Tutti Pop-Up", "Chod Rig"),
        )
        self.assertEqual(
            extract_tackle("0510 Lh Mirror 12lb 11 pink pup R."),
            ("Pink Pop-Up", "Running Rig"),
        )
        self.assertEqual(
            extract_tackle("1108 Lh Mirror 21lb x1 sqd/scpx bottom +stringer"),
            ("Squid & Scopex", None),
        )
        self.assertEqual(
            extract_tackle("Md 0540 Common 32lb 2oz pnt semi-fixed 13wraps"),
            ("Pineapple & Butyric Acid", "Semi-Fixed Rig"),
        )
        self.assertEqual(
            extract_tackle("0715 Rh Mirror 22-6 krill waft 🐷 rig"),
            ("Krill Wafter", "Bag and Stringer"),
        )
        self.assertEqual(
            extract_tackle("1200 Rh Mirror 23-5 K waft slD"),
            ("Krill Wafter", "Slip D Rig"),
        )
        self.assertEqual(
            extract_tackle("1000 Lh common 21-8 white Kr waft"),
            ("White Krill Wafter", None),
        )
        self.assertEqual(
            extract_tackle("1805 Rh Common 22-0 🌽"),
            ("Corn", None),
        )
        # Qbait intentionally dropped
        self.assertEqual(extract_tackle("Qbait Sq+Glm"), (None, None))

    def test_multi_catch_captions_stock_notes_and_followup_tackle(self) -> None:
        session = {
            "temp_session_id": "sess_031",
            "lake_name": "Pit 2",
            "start_time": "2024-04-16T08:00:00",
            "end_time": "2024-04-18T10:30:00",
            "notes": "Season: Pit 2 Season 24/25",
            "swim_stints": [
                {
                    "temp_stint_id": "sess_031_stint_01",
                    "swim_name": "Becks",
                    "started_at": "2024-04-16T08:00:00",
                    "ended_at": "2024-04-18T10:30:00",
                }
            ],
            "raw_lines": [
                "16-18 April m. 65%",
                "Becks 0800-1030",
                "17-",
                "Md 0540 Common 32lb 2oz pnt semi-fixed 13wraps",
                "18-",
                "Rh 0930 Common 31lb 0oz s2t pup",
                "Running",
                "Common 31lb",
                "Fat twin 2.0 32lb 2oz",
            ],
        }
        catches, excluded, _ = parse_session_catches(session)
        self.assertEqual(excluded, [])
        self.assertEqual(len(catches), 2)

        # First catch inherits day 17 and absorbs Fat twin 2.0 caption
        self.assertEqual(catches[0]["caught_at"], "2024-04-17T05:40:00")
        self.assertEqual(catches[0]["bait"], "Pineapple & Butyric Acid")
        self.assertEqual(catches[0]["rig"], "Semi-Fixed Rig")
        self.assertIn("Caption: Fat twin 2.0 32lb 2oz", catches[0]["notes"])

        # Second catch inherits day 18, gets 'Running Rig' from follow-up line, absorbs Common 31lb
        self.assertEqual(catches[1]["caught_at"], "2024-04-18T09:30:00")
        self.assertEqual(catches[1]["bait"], "Squid Tutti Pop-Up")
        self.assertEqual(catches[1]["rig"], "Running Rig")
        self.assertIn("Caption: Common 31lb", catches[1]["notes"])

    def test_comm_shorthand_attached_rod_and_stockie_note(self) -> None:
        session = {
            "temp_session_id": "sess_057",
            "lake_name": "Pit 2",
            "start_time": "2026-11-05T18:00:00",
            "end_time": "2026-11-07T12:00:00",
            "notes": "",
            "swim_stints": [
                {
                    "temp_stint_id": "sess_057_stint_01",
                    "swim_name": "Back Middle",
                    "started_at": "2026-11-05T18:00:00",
                    "ended_at": "2026-11-07T12:00:00",
                }
            ],
            "raw_lines": [
                "November 5-7 M 18/10/5%",
                "Back Middle 1800-",
                "0300Rh Comm ‘Nelson’ 34-8 K wafter",
                "Stockie from Jan 22 @14-5",
            ],
        }
        catches, _, _ = parse_session_catches(session)
        self.assertEqual(len(catches), 1)
        self.assertEqual(catches[0]["carp_type"], "Common")
        self.assertEqual(catches[0]["rod"], "Right")
        self.assertEqual(catches[0]["caught_at"], "2026-11-06T03:00:00")
        self.assertEqual(catches[0]["bait"], "Krill Wafter")
        self.assertIn("Stock note: Stockie from Jan 22 @14-5", catches[0]["notes"])


if __name__ == "__main__":
    unittest.main()