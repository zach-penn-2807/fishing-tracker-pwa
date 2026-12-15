from __future__ import annotations

import unittest
from datetime import time

from scripts.etl.step2_segment import (
    extract_time_pair,
    is_session_start,
    segment_lines,
)


class TestEtlStep2Segment(unittest.TestCase):
    def test_day_ranges_never_parse_as_clock_times(self) -> None:
        self.assertEqual(extract_time_pair("9-10th March 0700-1500 m.99%"), (time(7, 0), time(15, 0)))
        self.assertEqual(extract_time_pair("21-23rd October 0800-1200 m. 21%"), (time(8, 0), time(12, 0)))
        self.assertEqual(extract_time_pair("March 29-31 m.99%"), (None, None))
        self.assertEqual(extract_time_pair("October 1-3 m 78%-59% lq"), (None, None))
        self.assertEqual(extract_time_pair("11pm-9.30am hi"), (time(23, 0), time(9, 30)))

    def test_header_detection_accepts_month_first_and_rejects_captions_and_closures(self) -> None:
        self.assertTrue(is_session_start("March 29-31 m.99%"))
        self.assertTrue(is_session_start("May13-15 m 98%"))
        self.assertTrue(is_session_start("October 7-8 m94%"))
        self.assertTrue(is_session_start("2-4/10/25 1600-1100 M 69-87%"))
        self.assertTrue(is_session_start("6-9/5 2200-"))
        self.assertTrue(is_session_start("DOVECOTE 31/10/25"))
        self.assertTrue(is_session_start("10-11 little lake with Jake"))

        # Must NOT start phantom sessions
        self.assertFalse(is_session_start("43-8"))
        self.assertFalse(is_session_start("28-13"))
        self.assertFalse(is_session_start("31-10 Croatian cross"))
        self.assertFalse(is_session_start("May 23 Reeds/Lonely CLOSED FOR SPAWNING"))
        self.assertFalse(is_session_start("12/1915 Rh Comm 'Nelson' 36-14"))
        self.assertFalse(is_session_start("Sept 2nd"))
        self.assertFalse(is_session_start("17-"))

    def test_season_year_rollover_and_month_first_sessions_preserved(self) -> None:
        lines = [
            "Season 2020-21",
            "9-10th March 0700-1500 m.99%",
            "Point",
            "0930 md Common 33.8",
            "Pit 2 SEASON 2021/22",
            "March 29-31 m.99%",
            "0400-1900",
            "Point",
            "BLANK",
            "January 2-3 m. 0%",
            "Creek",
            "10.00 Lh Common 38lb-8oz s2t pop-up /chod",
        ]
        sessions = segment_lines(lines)
        self.assertEqual(len(sessions), 3)

        # Season 2020-21 March stays in 2020 with true 07:00-15:00 clock times
        self.assertEqual(sessions[0]["start_time"], "2020-03-09T07:00:00")
        self.assertEqual(sessions[0]["end_time"], "2020-03-10T15:00:00")

        # Season 2021/22 month-first March is preserved with body-line clock times 04:00-19:00
        self.assertEqual(sessions[1]["start_time"], "2021-03-29T04:00:00")
        self.assertEqual(sessions[1]["end_time"], "2021-03-31T19:00:00")

        # January after March rolls over to 2022 only after Dec/late season; wait -> Jan after Mar
        # Test explicit Dec -> Jan rollover as well
        lines_rollover = [
            "Pit 2 SEASON 2021/22",
            "October 19-21 m. 99%",
            "Point",
            "BLANK",
            "January 2-3 m. 0%",
            "Creek",
            "BLANK",
        ]
        rolled = segment_lines(lines_rollover)
        self.assertEqual(rolled[0]["start_time"][:4], "2021")
        self.assertEqual(rolled[1]["start_time"][:4], "2022")

    def test_slash_dates_cross_month_and_dovecote_override(self) -> None:
        lines = [
            "PIT 2 SEASON 22/23",
            "31-2 September 22 m 24%",
            "1700-1130",
            "Creek",
            "SEASON 25/26",
            "2-4/10/25 1600-1100 M 69-87%",
            "Posh",
            "DOVECOTE 31/10/25",
            "Motorway Swim",
            "40lb plus",
            "Season 26/27",
            "6-9/5 2200-",
            "Posh 2200-",
        ]
        sessions = segment_lines(lines)
        self.assertEqual(len(sessions), 4)

        # 31-2 September 22 -> Aug 31 to Sep 2, 2022
        self.assertEqual(sessions[0]["start_time"], "2022-08-31T17:00:00")
        self.assertEqual(sessions[0]["end_time"], "2022-09-02T11:30:00")

        # 2-4/10/25 -> Oct 2 to Oct 4, 2025 (not previous month)
        self.assertEqual(sessions[1]["start_time"], "2025-10-02T16:00:00")
        self.assertEqual(sessions[1]["end_time"], "2025-10-04T11:00:00")

        # DOVECOTE 31/10/25 -> Dovecote lake override
        self.assertEqual(sessions[2]["lake_name"], "Dovecote")
        self.assertEqual(sessions[2]["start_time"][:10], "2025-10-31")

        # 6-9/5 2200- -> May 6 to May 9, 2026
        self.assertEqual(sessions[3]["start_time"], "2026-05-06T22:00:00")
        self.assertEqual(sessions[3]["end_time"], "2026-05-09T12:00:00")

    def test_mid_session_swim_move_advances_day_chronologically(self) -> None:
        lines = [
            "Season 26/27",
            "October 1-3 m 78%-59% lq",
            "Side Bay 0800-1550",
            "Moved to Creek 1600 -1200",
            "Moved to Becks 1230-",
        ]
        sessions = segment_lines(lines)
        self.assertEqual(len(sessions), 1)
        stints = sessions[0]["swim_stints"]
        self.assertEqual([s["swim_name"] for s in stints], ["Side Bay", "Creek", "Becks"])
        # Stint timestamps must be monotonically non-decreasing (no inverted stint)
        for idx, stint in enumerate(stints):
            self.assertLessEqual(stint["started_at"], stint["ended_at"])
            if idx + 1 < len(stints):
                self.assertEqual(stint["ended_at"], stints[idx + 1]["started_at"])


if __name__ == "__main__":
    unittest.main()