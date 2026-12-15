"""
Step 2: Session & Swim Stint Segmentation for Dad's Legacy Fishing Notes.

Reads scripts/etl/output/step1_cleaned.txt, tracks season headers and lake
overrides, groups lines into session blocks, builds chronological swim_stints
(including mid-session swim moves), resolves accurate start/end timestamps,
and writes scripts/etl/output/step2_segmented.json for Step 3.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

MONTHS: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

CANONICAL_SWIMS: list[str] = [
    "Motorway Swim",
    "Back Middle",
    "Side Bay",
    "Car Park",
    "Point",
    "Creek",
    "Posh",
    "Becks",
    "Reeds",
    "Lonely",
    "Bay",
]

_MONTH_PATTERN = "|".join(sorted(MONTHS.keys(), key=len, reverse=True))

_SWIM_REGEX = re.compile(
    r"\b(" + "|".join(re.escape(s) for s in CANONICAL_SWIMS) + r")\b",
    flags=re.IGNORECASE,
)

# Matches season headers like:
# "Season 2020-21", "Pit 2 SEASON 2021/22", "PIT 2 SEASON 22/23", "SEASON 25/26"
_SEASON_RE = re.compile(r"\bseason\s+(\d{2,4})\s*[-/]\s*(\d{2,4})\b", re.IGNORECASE)

# Month-first header: "March 29-31 m.99%", "May13-15 m 98%", "October 31- 2 Nov m55%"
_MONTH_FIRST_RE = re.compile(
    rf"^\s*(?P<m1_name>{_MONTH_PATTERN})\s*(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\b",
    flags=re.IGNORECASE,
)

# Day-first header: "9-10th March", "31/1-2 February", "2-4/10/25", "9/8/25 am session"
_DAY_FIRST_RE = re.compile(
    r"^\s*(?P<d1>\d{1,2})(?:/(?P<m1>\d{1,2}))?(?:st|nd|rd|th)?\b"
)

_END_DAY_RE = re.compile(
    r"^\s*-\s*(?P<d2>\d{1,2})(?:/(?P<m2>\d{1,2}))?(?:/(?P<yr2>\d{2,4}))?(?:st|nd|rd|th)?\b"
)

_MONTH_NAME_RE = re.compile(rf"\b({_MONTH_PATTERN})\b", flags=re.IGNORECASE)

# Slash-date or slash-range: "24/4-26/4", "2-4/10/25", "9/8/25", "6-9/5", "31/1-2"
_SLASH_DATE_RE = re.compile(
    r"\b\d{1,2}(?:\s*-\s*\d{1,2})?/\d{1,2}(?:/\d{2,4})?\b"
)
_EXPLICIT_DMY_RE = re.compile(
    r"\b(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<yr>\d{2,4})\b"
)
_MONTH_YEAR_RE = re.compile(
    rf"\b(?:{_MONTH_PATTERN})\s+(?P<yr>\d{{2}})\b(?!\s*(?:%|[-–]|st|nd|rd|th))",
    flags=re.IGNORECASE,
)

# Strict clock token: 3-4 digits (0700, 1500), HH:MM/HH.MM (10.30, 18.30), or H(am|pm) (11pm, 7am).
# Intentionally excludes bare 1-2 digit day numbers so "9-10" or "21-23" never parse as clock times.
_CLOCK_TOKEN = (
    r"(?:\d{1,2}[.:]\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm)|(?<![\d/])\d{3,4}(?!\d))"
)
_TIME_PAIR_RE = re.compile(
    rf"(?<!\w)(?P<t1>{_CLOCK_TOKEN})\s*-\s*(?:(?:mon|tue|wed|thu|fri|sat|sun)\s+)?(?P<t2>{_CLOCK_TOKEN})?",
    re.IGNORECASE,
)
_SINGLE_CLOCK_RE = re.compile(rf"(?<!\w)(?P<t>{_CLOCK_TOKEN})(?!\w)", re.IGNORECASE)

_MOVE_RE = re.compile(r"\b(moved?|move)\b", re.IGNORECASE)
_LAKE_HEADER_RE = re.compile(r"\b(pit\s*2|little\s+lake|dovecote)\b", re.IGNORECASE)
_CLOSURE_RE = re.compile(r"\b(closed|spawning|khv|lockdown)\b", re.IGNORECASE)


def parse_season_years(header: str) -> tuple[int, int] | None:
    """Return (start_year, end_year) as 4-digit years from a season header."""
    m = _SEASON_RE.search(header)
    if not m:
        return None
    y1 = int(m.group(1))
    y2 = int(m.group(2))
    if y1 < 100:
        y1 += 2000
    if y2 < 100:
        y2 = (y1 // 100) * 100 + y2
        if y2 < y1:
            y2 += 100
    return y1, y2


def parse_clock_time(token: str | None, fallback: time) -> time:
    """Parse tokens like '0700', '18.30', '11pm', '9.30am' into datetime.time."""
    if not token:
        return fallback
    cleaned = token.strip().lower()
    meridiem = None
    if cleaned.endswith("am") or cleaned.endswith("pm"):
        meridiem = cleaned[-2:]
        cleaned = cleaned[:-2].strip()

    cleaned = cleaned.replace(".", ":")
    hour = fallback.hour
    minute = fallback.minute

    if ":" in cleaned:
        parts = cleaned.split(":", 1)
        try:
            hour = int(parts[0])
            minute = int(parts[1])
        except ValueError:
            return fallback
    elif cleaned.isdigit():
        if len(cleaned) in (3, 4):
            hour = int(cleaned[:-2])
            minute = int(cleaned[-2:])
        elif meridiem is not None:
            hour = int(cleaned)
            minute = 0
        else:
            return fallback
    else:
        return fallback

    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0

    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return time(hour=hour, minute=minute)
    return fallback


def extract_time_pair(line: str) -> tuple[time | None, time | None]:
    """Extract (start_clock, end_clock) from a line using strict clock-time matching.

    Returns (None, None) if no valid clock-time pair is present.
    """
    # Strip moon percentage blocks like 'm.47-23%' or 'M 78%-59%' before scanning
    cleaned = re.sub(
        r"\bm\.?\s*\d+(?:\s*%?\s*[-/~]\s*\d+)*%?",
        "",
        line,
        flags=re.IGNORECASE,
    )
    m = _TIME_PAIR_RE.search(cleaned)
    if not m:
        return None, None
    t1_raw = m.group("t1")
    t2_raw = m.group("t2")
    sentinel = time(0, 0)
    t1 = parse_clock_time(t1_raw, sentinel)
    if t1 == sentinel and not re.match(r"^(?:0?0[:.]?00|12\s*am)$", t1_raw.strip(), re.IGNORECASE):
        return None, None
    t2 = parse_clock_time(t2_raw, time(12, 0)) if t2_raw else None
    return t1, t2


def find_swims_in_line(line: str) -> list[str]:
    """Return canonical swim names present in a line in order of appearance."""
    seen: list[str] = []
    for match in _SWIM_REGEX.finditer(line):
        canonical = next(s for s in CANONICAL_SWIMS if s.lower() == match.group(0).lower())
        if canonical not in seen:
            seen.append(canonical)
    return seen


def detect_lake_override(line: str, current_lake: str) -> str:
    """Detect explicit lake overrides in headers/lines; otherwise keep current_lake."""
    lower = line.lower()
    if "dovecote" in lower:
        return "Dovecote"
    if "little lake" in lower:
        return "Little Lake"
    if re.search(r"\bpit\s*2\b", lower):
        return "Pit 2"
    return current_lake


def is_session_start(line: str) -> bool:
    """Return True if line starts a fishing session block.

    Supports month-first ('March 29-31 m.99%', 'May13-15'), day-first ('9-10th March',
    '31-2 September 22'), slash-dates ('2-4/10/25', '6-9/5 2200-'), and explicit lake
    headers ('DOVECOTE 31/10/25', '10-11 little lake with Jake', '11-12 Pit 2').
    Excludes catch timestamps ('12/1915 Rh'), closure notices, bare day markers
    ('17-', 'Sept 2nd', '21/8'), and standalone weight captions ('43-8', '28-13').
    """
    stripped = line.strip()
    if not stripped:
        return False

    # Never treat catch day/time lines ('12/1915 Rh'), bare date markers ('21/8', '17-'),
    # or fishery closure notes ('May 23 Reeds/Lonely CLOSED FOR SPAWNING') as sessions.
    if re.match(r"^\d{1,2}/\d{3,4}\b", stripped):
        return False
    if re.match(r"^\d{1,2}/\d{1,2}$", stripped):
        return False
    if re.match(r"^\d{1,2}\s*-\s*$", stripped):
        return False
    if _CLOSURE_RE.search(stripped):
        return False
    if re.match(
        rf"^(?:{_MONTH_PATTERN})\s+\d{{1,2}}(?:st|nd|rd|th)?$",
        stripped,
        re.IGNORECASE,
    ):
        return False

    # Explicit Dovecote header with date ('DOVECOTE 31/10/25')
    if "dovecote" in stripped.lower() and _EXPLICIT_DMY_RE.search(stripped):
        return True

    # Month-first header ('March 29-31', 'May13-15 m 98%', 'January 13 day only', 'September 25 m.75%')
    m_first = _MONTH_FIRST_RE.match(stripped)
    if m_first:
        after = stripped[m_first.end() :]
        if (
            _END_DAY_RE.match(after)
            or re.search(r"(?:day\s+only|\bm\.?\s*\d+%|\d{3,4})", stripped, re.IGNORECASE)
        ):
            return True
        return False

    # Day-first header
    lead = _DAY_FIRST_RE.match(stripped)
    if not lead:
        return False

    has_month_name = bool(_MONTH_NAME_RE.search(stripped))
    has_slash_date = bool(_SLASH_DATE_RE.search(stripped))
    if has_month_name or has_slash_date:
        return True

    # Day-range without month/slash is only a session when paired with an explicit lake
    # override (e.g., '10-11 little lake with Jake', '11-12 Pit 2') — prevents weight
    # captions like '43-8' or '28-13' from starting phantom sessions.
    after_lead = stripped[lead.end() :]
    if _END_DAY_RE.match(after_lead) and _LAKE_HEADER_RE.search(stripped):
        return True

    return False


def _resolve_season_year(
    month: int,
    season_years: tuple[int, int] | None,
    current_year: int | None,
    last_month_in_season: int | None,
) -> int:
    """Resolve calendar year chronologically within a season.

    Starts at season start_year and only advances to end_year when the month
    wraps past December into a smaller month (e.g., Dec -> Jan).
    """
    if not season_years:
        return current_year or 2023
    start_yr, end_yr = season_years
    base_yr = current_year if current_year is not None else start_yr
    if (
        last_month_in_season is not None
        and month < last_month_in_season
        and base_yr < end_yr
        and last_month_in_season >= 10
        and month <= 3
    ):
        return end_yr
    return base_yr


def build_session_dates(
    line: str,
    season_years: tuple[int, int] | None,
    current_year: int | None,
    last_month_in_season: int | None,
    last_month: int,
) -> tuple[datetime, datetime, int, int, bool]:
    """Parse session start/end datetimes from a header line.

    Returns (start_dt, end_dt, resolved_end_month, resolved_end_year, has_explicit_clock).
    """
    d1 = 1
    d2 = 1
    start_month = last_month
    end_month = last_month
    explicit_yr: int | None = None

    m_first = _MONTH_FIRST_RE.match(line)
    lead = _DAY_FIRST_RE.match(line)
    dmy = _EXPLICIT_DMY_RE.search(line)

    if "dovecote" in line.lower() and dmy:
        d1 = d2 = int(dmy.group("d"))
        start_month = end_month = int(dmy.group("m"))
        explicit_yr = int(dmy.group("yr"))
    elif m_first:
        start_month = MONTHS[m_first.group("m1_name").lower()]
        d1 = int(m_first.group("d1"))
        after = line[m_first.end() :]
        end_m = _END_DAY_RE.match(after)
        d2 = int(end_m.group("d2")) if end_m and end_m.group("d2") else d1
        all_months = [MONTHS[m.group(1).lower()] for m in _MONTH_NAME_RE.finditer(line)]
        if len(all_months) > 1:
            end_month = all_months[-1]
        elif end_m and end_m.group("m2"):
            end_month = int(end_m.group("m2"))
        else:
            end_month = start_month
    elif lead:
        d1 = int(lead.group("d1"))
        m1_raw = lead.group("m1")
        after = line[lead.end() :]
        end_m = _END_DAY_RE.match(after)
        d2 = int(end_m.group("d2")) if end_m and end_m.group("d2") else d1
        m2_raw = end_m.group("m2") if end_m else None
        if end_m and end_m.group("yr2"):
            explicit_yr = int(end_m.group("yr2"))

        all_months = [MONTHS[m.group(1).lower()] for m in _MONTH_NAME_RE.finditer(line)]
        if all_months:
            if len(all_months) > 1:
                start_month = all_months[0]
                end_month = all_months[-1]
            elif m1_raw:
                start_month = int(m1_raw)
                end_month = all_months[0]
            else:
                end_month = all_months[0]
                # Cross-month shorthand like "31-2 September 22" (Aug 31 -> Sep 2)
                if d1 > d2:
                    start_month = 12 if end_month == 1 else end_month - 1
                else:
                    start_month = end_month
        elif m1_raw or m2_raw:
            start_month = int(m1_raw) if m1_raw else int(m2_raw)  # type: ignore[arg-type]
            end_month = int(m2_raw) if m2_raw else start_month
        else:
            start_month = end_month = last_month

    # Check for explicit 2- or 4-digit year suffix (e.g. '9/8/25', '2-4/10/25', 'November 23')
    if explicit_yr is None and dmy:
        explicit_yr = int(dmy.group("yr"))
    if explicit_yr is None and m_first is None:
        my_match = _MONTH_YEAR_RE.search(line)
        if my_match:
            cand_yr = int(my_match.group("yr"))
            if 20 <= cand_yr <= 30:
                explicit_yr = cand_yr

    if explicit_yr is not None:
        if explicit_yr < 100:
            explicit_yr += 2000
        start_year = end_year = explicit_yr
    else:
        start_year = _resolve_season_year(
            start_month, season_years, current_year, last_month_in_season
        )
        end_year = start_year

    if end_month < start_month and end_year == start_year:
        end_year += 1

    t1, t2 = extract_time_pair(line)
    has_explicit_clock = t1 is not None
    start_clock = t1 if t1 is not None else time(8, 0)
    end_clock = t2 if t2 is not None else time(12, 0)

    try:
        start_dt = datetime.combine(datetime(start_year, start_month, d1).date(), start_clock)
    except ValueError:
        start_dt = datetime.combine(
            datetime(start_year, start_month, min(d1, 28)).date(), start_clock
        )

    try:
        end_dt = datetime.combine(datetime(end_year, end_month, d2).date(), end_clock)
    except ValueError:
        end_dt = datetime.combine(
            datetime(end_year, end_month, min(d2, 28)).date(), end_clock
        )

    if end_dt <= start_dt:
        end_dt = start_dt + timedelta(hours=12)

    return start_dt, end_dt, end_month, end_year, has_explicit_clock


def _apply_body_clock_pair(sess: dict, t1: time, t2: time | None) -> None:
    """Update a session's start/end clock times from a body line when header lacked them."""
    start_dt = datetime.fromisoformat(sess["start_time"])
    end_dt = datetime.fromisoformat(sess["end_time"])

    new_start = datetime.combine(start_dt.date(), t1)
    end_clock = t2 if t2 is not None else time(12, 0)
    new_end = datetime.combine(end_dt.date(), end_clock)
    if new_end <= new_start:
        new_end = new_start + timedelta(hours=12)

    sess["start_time"] = new_start.isoformat()
    sess["end_time"] = new_end.isoformat()
    sess["_has_explicit_clock"] = True

    if sess["swim_stints"]:
        sess["swim_stints"][0]["started_at"] = sess["start_time"]
        if len(sess["swim_stints"]) == 1:
            sess["swim_stints"][0]["ended_at"] = sess["end_time"]


def _resolve_move_datetime(line: str, sess: dict) -> tuple[datetime, bool]:
    """Resolve the timestamp for a mid-session swim move inside a session window."""
    sess_start = datetime.fromisoformat(sess["start_time"])
    sess_end = datetime.fromisoformat(sess["end_time"])

    # Check for explicit day/month like '7am 2/1' or '3/4 1600-' or '27/2/'
    dm_match = re.search(r"\b(?P<d>\d{1,2})/(?P<m>\d{1,2})\b", line)
    target_date = sess_start.date()
    if dm_match:
        day_num = int(dm_match.group("d"))
        month_num = int(dm_match.group("m"))
        cur = sess_start.date()
        while cur <= sess_end.date():
            if cur.day == day_num and cur.month == month_num:
                target_date = cur
                break
            cur += timedelta(days=1)

    t1, _ = extract_time_pair(line)
    if t1 is not None:
        move_clock = t1
        inferred = False
    else:
        single_m = _SINGLE_CLOCK_RE.search(line)
        if single_m:
            move_clock = parse_clock_time(single_m.group("t"), time(12, 0))
            inferred = False
        else:
            move_clock = time(12, 0)
            inferred = True

    move_dt = datetime.combine(target_date, move_clock)
    # If no explicit date was given and the time precedes the previous stint start,
    # advance by one day (e.g., started at 19:00, moved at 08:30 the next morning).
    prev_start = (
        datetime.fromisoformat(sess["swim_stints"][-1]["started_at"])
        if sess["swim_stints"]
        else sess_start
    )
    if not dm_match and move_dt <= prev_start and target_date < sess_end.date():
        move_dt = datetime.combine(target_date + timedelta(days=1), move_clock)

    if move_dt < sess_start:
        move_dt = sess_start
    elif move_dt > sess_end:
        move_dt = sess_end

    return move_dt, inferred


def segment_lines(lines: list[str]) -> list[dict]:
    """Segment cleaned lines into structured session blocks and swim stints."""
    sessions: list[dict] = []
    current_session: dict | None = None
    current_season_label: str | None = None
    current_season_years: tuple[int, int] | None = None
    current_year: int | None = None
    last_month_in_season: int | None = None
    last_month: int = 3
    session_counter = 0

    def finalize_session(sess: dict | None) -> None:
        if not sess:
            return
        sess.pop("_has_explicit_clock", None)
        stints = sess["swim_stints"]
        sess_start = sess["start_time"]
        sess_end = sess["end_time"]

        if stints:
            stints[0]["started_at"] = sess_start
            for idx, stint in enumerate(stints):
                if idx + 1 < len(stints):
                    next_start = stints[idx + 1]["started_at"]
                    if next_start < stint["started_at"]:
                        next_start = stint["started_at"]
                        stints[idx + 1]["started_at"] = next_start
                    stint["ended_at"] = next_start
                else:
                    stint["ended_at"] = sess_end
        else:
            stints.append(
                {
                    "temp_stint_id": f"{sess['temp_session_id']}_stint_01",
                    "swim_name": "Unknown Swim",
                    "started_at": sess_start,
                    "ended_at": sess_end,
                    "inferred": True,
                }
            )

        sessions.append(sess)

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        season_years = parse_season_years(line)
        if season_years:
            finalize_session(current_session)
            current_session = None
            current_season_label = line
            current_season_years = season_years
            current_year = season_years[0]
            last_month_in_season = None
            continue

        if is_session_start(line):
            finalize_session(current_session)
            session_counter += 1
            lake = detect_lake_override(line, "Pit 2")
            start_dt, end_dt, resolved_month, resolved_year, has_clock = build_session_dates(
                line,
                current_season_years,
                current_year,
                last_month_in_season,
                last_month,
            )
            last_month = resolved_month
            last_month_in_season = resolved_month
            current_year = resolved_year

            sess_id = f"sess_{session_counter:03d}"
            initial_swims = find_swims_in_line(line)
            stints: list[dict] = []
            for s_idx, swim_name in enumerate(initial_swims, start=1):
                stints.append(
                    {
                        "temp_stint_id": f"{sess_id}_stint_{s_idx:02d}",
                        "swim_name": swim_name,
                        "started_at": start_dt.isoformat(),
                        "ended_at": end_dt.isoformat() if len(initial_swims) == 1 else None,
                        "inferred": False,
                    }
                )

            current_session = {
                "temp_session_id": sess_id,
                "season": current_season_label,
                "lake_name": lake,
                "header_raw": line,
                "start_time": start_dt.isoformat(),
                "end_time": end_dt.isoformat(),
                "notes": f"Season: {current_season_label}" if current_season_label else "",
                "swim_stints": stints,
                "raw_lines": [line],
                "_has_explicit_clock": has_clock,
            }
            continue

        if current_session is None:
            continue

        current_session["raw_lines"].append(line)
        current_session["lake_name"] = detect_lake_override(line, current_session["lake_name"])

        # Skip pure guest swim declarations (e.g. 'Jake in the reeds')
        if re.search(r"\bjake\s+in\s+the\b", line, re.IGNORECASE):
            continue

        line_swims = find_swims_in_line(line)
        t1, t2 = extract_time_pair(line)

        # If the header had no clock pair and an early body line supplies one (e.g. '0400-1900'
        # or 'Point 0900-1700'), apply it to the session before processing moves.
        if (
            not current_session["_has_explicit_clock"]
            and t1 is not None
            and not _MOVE_RE.search(line)
            and len(current_session["swim_stints"]) <= 1
            and len(current_session["raw_lines"]) <= 5
        ):
            _apply_body_clock_pair(current_session, t1, t2)

        if line_swims:
            stints = current_session["swim_stints"]
            is_move = bool(_MOVE_RE.search(line))
            for swim_name in line_swims:
                existing_names = [s["swim_name"] for s in stints]
                if not stints:
                    stints.append(
                        {
                            "temp_stint_id": f"{current_session['temp_session_id']}_stint_01",
                            "swim_name": swim_name,
                            "started_at": current_session["start_time"],
                            "ended_at": current_session["end_time"],
                            "inferred": False,
                        }
                    )
                elif is_move or swim_name not in existing_names:
                    move_dt, inferred = _resolve_move_datetime(line, current_session)
                    stint_num = len(stints) + 1
                    stints.append(
                        {
                            "temp_stint_id": f"{current_session['temp_session_id']}_stint_{stint_num:02d}",
                            "swim_name": swim_name,
                            "started_at": move_dt.isoformat(),
                            "ended_at": current_session["end_time"],
                            "inferred": inferred,
                        }
                    )

    finalize_session(current_session)
    return sessions


def main() -> None:
    etl_dir = Path(__file__).resolve().parent
    input_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else etl_dir / "output" / "step1_cleaned.txt"
    )
    output_path = etl_dir / "output" / "step2_segmented.json"

    if not input_path.exists():
        print(f"Error: Cleaned file not found at {input_path}")
        print("Run step1_normalize.py first.")
        sys.exit(1)

    lines = input_path.read_text(encoding="utf-8").splitlines()
    sessions = segment_lines(lines)

    payload = {
        "step": 2,
        "source_file": str(input_path),
        "session_count": len(sessions),
        "total_swim_stints": sum(len(s["swim_stints"]) for s in sessions),
        "sessions": sessions,
    }

    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote segmented sessions to: {output_path}")
    print(f"Sessions detected:           {payload['session_count']}")
    print(f"Swim stints generated:       {payload['total_swim_stints']}")
    print("\nSample first 3 sessions:")
    for s in sessions[:3]:
        swims_summary = ", ".join(
            f"{st['swim_name']} ({st['started_at']} -> {st['ended_at']})"
            for st in s["swim_stints"]
        )
        print(
            f"  • {s['temp_session_id']} [{s['lake_name']}] {s['header_raw']} | Stints: {swims_summary}"
        )


if __name__ == "__main__":
    main()