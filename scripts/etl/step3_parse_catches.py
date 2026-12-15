"""
Step 3: Catch Parsing, Moon Calculation & v2.1 Tackle Mapping.

Reads scripts/etl/output/step2_segmented.json, parses valid Mirror/Common carp
catches (defaulting weight-bearing lines without an explicit species to
'Mirror'), deduplicates photo-caption and stock-history lines into catch notes,
extracts canonical v2.1 bait and rig fields, computes moon illumination % and
phase via src/utils/moon.py:calculate_moon_details(), and writes
scripts/etl/output/step3_parsed.json.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils.moon import calculate_moon_details  # noqa: E402

LB_TO_GRAMS = 453.59237
OZ_TO_GRAMS = 28.349523125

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

_SWIM_REGEX = re.compile(
    r"\b(" + "|".join(re.escape(s) for s in CANONICAL_SWIMS) + r")\b",
    flags=re.IGNORECASE,
)
_MOVE_RE = re.compile(r"\b(moved?|move)\b", re.IGNORECASE)

# Supports both spaced ('0310 Rh') and attached ('0300Rh') rod shorthand
_ROD_RE = re.compile(
    r"(?:(?<=\d)|\b)(lh|left|md|middle|rh|right)\b",
    re.IGNORECASE,
)
_CATCH_TIME_RE = re.compile(
    r"^\s*(?:(?P<day>\d{1,2})/)?(?P<clock>\d{1,2}[.:]\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm)|\d{3,4})(?=\b|lh|rh|md)",
    re.IGNORECASE,
)
_INLINE_TIME_RE = re.compile(
    r"\b(?P<clock>\d{1,2}[.:]\d{2}\s*(?:am|pm)?|\d{3,4})\b",
    re.IGNORECASE,
)

# Standalone day markers inside a session ('17-', '18-', '21/8', 'Sept 2nd')
_DAY_MARKER_DASH_RE = re.compile(r"^\s*(?P<day>\d{1,2})\s*-\s*$")
_DAY_MARKER_SLASH_RE = re.compile(r"^\s*(?P<day>\d{1,2})/(?P<month>\d{1,2})\s*$")
_DAY_MARKER_MONTH_RE = re.compile(
    r"^\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?\s*$",
    re.IGNORECASE,
)

_HYPHEN_WEIGHT_RE = re.compile(r"\b(?P<lb>\d{1,3})\s*[-–]\s*(?P<oz>\d{1,2})\b")
_DECIMAL_WEIGHT_RE = re.compile(r"\b(?P<lb>\d{1,3})\.(?P<oz>\d{1,2})\b")
_WHOLE_LB_RE = re.compile(r"\b(?P<lb>\d{1,3})\s*(?:lb|lbs)\b", re.IGNORECASE)

_COMMON_RE = re.compile(r"\b(?:common|comm)\b", re.IGNORECASE)
_STOCK_NOTE_RE = re.compile(r"\b(?:stockie|stocking)\b", re.IGNORECASE)

EXCLUSION_PHRASES = (
    "tench",
    "cat 16",
    "catfish",
    "lost one",
    "lost fish",
    "hook pull",
    "hook link broke",
    "guest",
)

METADATA_ONLY_PHRASES = (
    "blank",
    "lockdown",
    "closed",
    "spawning",
    "khv",
    "receiver",
    "reciever",
    "battery",
    "varta",
    "duracell",
    "energiser",
)

# Ordered most-specific first; colors remain separate entries, Qbait intentionally dropped.
_BAIT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bwhite\s+(?:krill|kr|k)\s+waft(?:er)?\b", re.IGNORECASE), "White Krill Wafter"),
    (re.compile(r"\b(?:krill|kr|k)\s+waft(?:er)?\b", re.IGNORECASE), "Krill Wafter"),
    (re.compile(r"\bkrill\s+(?:pop[- ]?up|pup)\b", re.IGNORECASE), "Krill Pop-Up"),
    (re.compile(r"\bkrill\b", re.IGNORECASE), "Krill"),
    (re.compile(r"\bwhite\s+s?2t\s+(?:pop[- ]?up|pup)\b", re.IGNORECASE), "White Squid Tutti Pop-Up"),
    (re.compile(r"\bwhite\s+s?2t\b", re.IGNORECASE), "White Squid Tutti"),
    (re.compile(r"\bpink\s+s?2t\s+(?:pop[- ]?up|pup)\b", re.IGNORECASE), "Pink Squid Tutti Pop-Up"),
    (re.compile(r"\bpink\s+s?2t\b", re.IGNORECASE), "Pink Squid Tutti"),
    (re.compile(r"\bs2t\s+hr\b", re.IGNORECASE), "Squid Tutti Wafter"),
    (re.compile(r"\bs2t\s+(?:pop[- ]?up|pup)\b", re.IGNORECASE), "Squid Tutti Pop-Up"),
    (re.compile(r"\bs2t\b", re.IGNORECASE), "Squid Tutti"),
    (re.compile(r"\bpink\s+(?:pop[- ]?up|pup)\b", re.IGNORECASE), "Pink Pop-Up"),
    (re.compile(r"\bsqd\s*/\s*scpx\b", re.IGNORECASE), "Squid & Scopex"),
    (re.compile(r"\bpnt\b", re.IGNORECASE), "Pineapple & Butyric Acid"),
    (re.compile(r"\byell(?:ow)?\s+nut\b", re.IGNORECASE), "Yellow Nut"),
    (re.compile(r"(?:\bcorn\b|🌽)", re.IGNORECASE), "Corn"),
)

# Ordered most-specific first.
_RIG_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bchod\b", re.IGNORECASE), "Chod Rig"),
    (re.compile(r"\bsld\b", re.IGNORECASE), "Slip D Rig"),
    (re.compile(r"🐷(?:\s*rig)?", re.IGNORECASE), "Bag and Stringer"),
    (re.compile(r"\bsemi[- ]?fixed\b", re.IGNORECASE), "Semi-Fixed Rig"),
    (re.compile(r"\bfixed\s*,?\s*short\s+rig\b", re.IGNORECASE), "Fixed Short Rig"),
    (re.compile(r"\brunning(?:\s+rig)?\b", re.IGNORECASE), "Running Rig"),
    (re.compile(r"(?:pop[- ]?up|pup)\s+r\.?(?:\s|$)", re.IGNORECASE), "Running Rig"),
)


def imperial_to_grams(lb: int, oz: int = 0) -> int:
    """Convert UK lb + oz to integer grams."""
    return int(round(lb * LB_TO_GRAMS + oz * OZ_TO_GRAMS))


def find_swims_in_line(line: str) -> list[str]:
    """Return canonical swim names present in a line in order of appearance."""
    seen: list[str] = []
    for match in _SWIM_REGEX.finditer(line):
        canonical = next(s for s in CANONICAL_SWIMS if s.lower() == match.group(0).lower())
        if canonical not in seen:
            seen.append(canonical)
    return seen


def parse_clock_time(token: str | None, fallback: time) -> time:
    """Parse clock tokens like '0700', '1500', '18.30', '11pm', '9.30am' into time."""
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


def normalize_rod(token: str) -> str:
    """Map rod shorthand to v2 schema rod values ('Left', 'Middle', 'Right')."""
    low = token.lower()
    if low in ("lh", "left"):
        return "Left"
    if low in ("md", "m", "middle"):
        return "Middle"
    return "Right"


def extract_tackle(line: str) -> tuple[str | None, str | None]:
    """Extract canonical (bait, rig) from a catch or follow-up note line."""
    bait: str | None = None
    rig: str | None = None

    for pattern, canonical_bait in _BAIT_PATTERNS:
        if pattern.search(line):
            bait = canonical_bait
            break

    for pattern, canonical_rig in _RIG_PATTERNS:
        if pattern.search(line):
            rig = canonical_rig
            break

    return bait, rig


def extract_weight_grams(line: str) -> tuple[int | None, str | None]:
    """
    Extract integer weight_grams and optional note from a line.
    Supports '43lb8oz', '38lb 8oz', '30lb-10oz', '38-8', '33.8', '30lb4', '40lb plus'.
    Ignores moon percentages ('99%'), date ranges ('10-11th'), and leading times.
    """
    cleaned = re.sub(r"\bm\.?\s*\d+(?:\s*[-/~]\s*\d+)*%", "", line, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d{1,2}\s*-\s*\d{1,2}(?:st|nd|rd|th)\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*(?:\d{1,2}/)?\d{3,4}(?=\b|lh|rh|md)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*\d{1,2}[.:]\d{2}\b", "", cleaned)

    m_plus = re.search(r"\b(\d{1,3})\s*(?:lb|lbs)?\s*(?:plus|\+)\b", cleaned, re.IGNORECASE)
    if m_plus:
        lb = int(m_plus.group(1))
        return imperial_to_grams(lb, 0), f"Approximate weight from '{m_plus.group(0).strip()}'"

    m_lb_oz = re.search(
        r"\b(?P<lb>\d{1,3})\s*(?:lb|lbs)\s*(?:[-–\s])?\s*(?P<oz>\d{1,2})?\s*(?:oz)?\b",
        cleaned,
        re.IGNORECASE,
    )
    if m_lb_oz:
        lb = int(m_lb_oz.group("lb"))
        oz = int(m_lb_oz.group("oz")) if m_lb_oz.group("oz") else 0
        if oz <= 15:
            return imperial_to_grams(lb, oz), None

    m_hyphen = _HYPHEN_WEIGHT_RE.search(cleaned)
    if m_hyphen:
        lb = int(m_hyphen.group("lb"))
        oz = int(m_hyphen.group("oz"))
        if oz <= 15 and lb >= 5:
            return imperial_to_grams(lb, oz), f"Parsed '{m_hyphen.group(0)}' as {lb}lb {oz}oz"

    m_dec = _DECIMAL_WEIGHT_RE.search(cleaned)
    if m_dec:
        lb = int(m_dec.group("lb"))
        oz = int(m_dec.group("oz"))
        if oz <= 15 and lb >= 5:
            return (
                imperial_to_grams(lb, oz),
                f"Parsed decimal '{m_dec.group(0)}' as {lb}lb {oz}oz",
            )

    m_whole = _WHOLE_LB_RE.search(cleaned)
    if m_whole:
        lb = int(m_whole.group("lb"))
        return imperial_to_grams(lb, 0), None

    return None, None


def _extract_day_marker(line: str) -> int | None:
    """Return day-of-month if line is a standalone day marker ('17-', '21/8', 'Sept 2nd')."""
    for regex in (_DAY_MARKER_DASH_RE, _DAY_MARKER_SLASH_RE, _DAY_MARKER_MONTH_RE):
        m = regex.match(line)
        if m:
            return int(m.group("day"))
    return None


def resolve_catch_timestamp(
    line: str,
    session: dict,
    active_day: int | None = None,
) -> str:
    """Resolve an ISO-8601 caught_at timestamp within the session's date range."""
    sess_start = datetime.fromisoformat(session["start_time"])
    sess_end = datetime.fromisoformat(session["end_time"])

    m = _CATCH_TIME_RE.search(line)
    day_str = m.group("day") if m else None
    clock_str = m.group("clock") if m else None

    if clock_str is None:
        inline_m = _INLINE_TIME_RE.search(line)
        if inline_m:
            clock_str = inline_m.group("clock")

    if clock_str is None:
        midpoint = sess_start + (sess_end - sess_start) / 2
        return midpoint.replace(microsecond=0).isoformat()

    clock = parse_clock_time(clock_str, sess_start.time())
    day_hint = int(day_str) if day_str else active_day

    target_date = sess_start.date()
    if day_hint is not None:
        cur = sess_start.date()
        while cur <= sess_end.date():
            if cur.day == day_hint:
                target_date = cur
                break
            cur += timedelta(days=1)
    else:
        candidate_start = datetime.combine(sess_start.date(), clock)
        if candidate_start < sess_start and sess_end.date() > sess_start.date():
            target_date = sess_start.date() + timedelta(days=1)

    dt = datetime.combine(target_date, clock)
    if dt < sess_start:
        dt = sess_start
    elif dt > sess_end:
        dt = sess_end
    return dt.replace(microsecond=0).isoformat()


def find_matching_stint(session: dict, caught_at_iso: str) -> dict:
    """Return the swim stint covering caught_at_iso, falling back to the last stint."""
    stints = session.get("swim_stints", [])
    if not stints:
        return {
            "temp_stint_id": f"{session['temp_session_id']}_stint_01",
            "swim_name": "Unknown Swim",
        }
    caught_dt = datetime.fromisoformat(caught_at_iso)
    for stint in stints:
        st_start = datetime.fromisoformat(stint["started_at"])
        st_end = datetime.fromisoformat(stint["ended_at"])
        if st_start <= caught_dt <= st_end:
            return stint
    return stints[-1]


def compute_moon(caught_at_iso: str) -> tuple[float, str]:
    """Compute (moon_illumination_pct, moon_phase) via src/utils/moon.py."""
    dt = datetime.fromisoformat(caught_at_iso)
    info = calculate_moon_details(dt)
    pct = round(float(info["illumination_pct"]), 1)
    phase = str(info["phase_name"])
    return pct, phase


def parse_session_catches(session: dict) -> tuple[list[dict], list[dict], int]:
    """
    Parse raw_lines inside a session into (catches, excluded_items, context_count).
    - Weight-bearing lines without explicit 'Common'/'Comm' default to 'Mirror'.
    - Caption-style weight lines (no rod, no time) matching any catch in the
      current session within 65g are attached as captions rather than duplicated.
    - Stock-history notes ('Stockie from ... @14-5') fold into the preceding catch.
    - Extracts canonical v2.1 bait and rig (including from immediate follow-up lines).
    """
    catches: list[dict] = []
    excluded: list[dict] = []
    context_count = 0
    extra_session_notes: list[str] = []
    in_guest_block = False
    active_day: int | None = None

    body_lines = session.get("raw_lines", [])[1:]

    for line in body_lines:
        stripped = line.strip()
        if not stripped:
            continue

        low = stripped.lower()

        if "guest" in low or re.search(r"\bjake\s+in\s+the\b", low):
            in_guest_block = True
            excluded.append(
                {
                    "temp_session_id": session["temp_session_id"],
                    "line": stripped,
                    "reason": "Guest session block marker",
                }
            )
            continue

        if low.startswith("me ") or low == "me":
            in_guest_block = False
            context_count += 1
            continue

        if in_guest_block:
            excluded.append(
                {
                    "temp_session_id": session["temp_session_id"],
                    "line": stripped,
                    "reason": "Guest catch (excluded per rule)",
                }
            )
            continue

        day_marker = _extract_day_marker(stripped)
        if day_marker is not None:
            active_day = day_marker
            context_count += 1
            continue

        if any(phrase in low for phrase in EXCLUSION_PHRASES):
            excluded.append(
                {
                    "temp_session_id": session["temp_session_id"],
                    "line": stripped,
                    "reason": "Non-carp or lost fish / hook pull",
                }
            )
            continue

        if any(phrase in low for phrase in METADATA_ONLY_PHRASES):
            context_count += 1
            if any(
                k in low
                for k in (
                    "receiver",
                    "reciever",
                    "battery",
                    "varta",
                    "duracell",
                    "energiser",
                    "spawning",
                    "khv",
                    "lockdown",
                )
            ):
                extra_session_notes.append(stripped)
            continue

        # Pure swim, move, moon %, or time-window lines belong to session/stint metadata
        if (
            _MOVE_RE.search(stripped)
            or re.match(r"^[mM]\.?\s*\d+", stripped)
            or re.match(r"^\d{1,2}(?:[:.]\d{2})?\s*-\s*\d{0,4}", stripped)
            or (find_swims_in_line(stripped) and not extract_weight_grams(stripped)[0])
        ):
            context_count += 1
            continue

        weight_grams, weight_note = extract_weight_grams(stripped)
        rod_match = _ROD_RE.search(stripped)
        time_match = _CATCH_TIME_RE.search(stripped) or _INLINE_TIME_RE.search(stripped)

        if weight_grams is None:
            # Qualitative follow-up note (rig, bait, named fish caption without weight)
            context_count += 1
            if catches:
                catches[-1]["notes"] += f" | {stripped}"
                follow_bait, follow_rig = extract_tackle(stripped)
                if follow_bait and not catches[-1]["bait"]:
                    catches[-1]["bait"] = follow_bait
                if follow_rig and not catches[-1]["rig"]:
                    catches[-1]["rig"] = follow_rig
            else:
                extra_session_notes.append(stripped)
            continue

        # Stock-history notes ('Stockie from Jan 22 @14-5', 'AJS Nov 22 stocking @12-13')
        if catches and not rod_match and not time_match and _STOCK_NOTE_RE.search(stripped):
            catches[-1]["notes"] += f" | Stock note: {stripped}"
            context_count += 1
            continue

        # Multi-catch photo-caption check: no rod, no time, and within 65g of any catch in session
        if catches and not rod_match and not time_match:
            matched_catch = next(
                (c for c in reversed(catches) if abs(c["weight_grams"] - weight_grams) <= 65),
                None,
            )
            if matched_catch is not None:
                matched_catch["notes"] += f" | Caption: {stripped}"
                context_count += 1
                continue

        carp_type = "Common" if _COMMON_RE.search(stripped) else "Mirror"
        rod = normalize_rod(rod_match.group(1)) if rod_match else "Middle"
        caught_at = resolve_catch_timestamp(stripped, session, active_day=active_day)
        stint = find_matching_stint(session, caught_at)
        moon_pct, moon_phase = compute_moon(caught_at)
        bait, rig = extract_tackle(stripped)

        notes_parts = [f"Raw line: {stripped}"]
        if weight_note:
            notes_parts.append(weight_note)

        catches.append(
            {
                "temp_stint_id": stint["temp_stint_id"],
                "lake_name": session["lake_name"],
                "swim_name": stint["swim_name"],
                "carp_type": carp_type,
                "rod": rod,
                "weight_grams": weight_grams,
                "caught_at": caught_at,
                "moon_illumination_pct": moon_pct,
                "moon_phase": moon_phase,
                "bait": bait,
                "rig": rig,
                "description": stripped,
                "notes": " | ".join(notes_parts),
            }
        )

    if extra_session_notes:
        existing = session.get("notes", "")
        session["notes"] = " | ".join([existing] + extra_session_notes).strip(" |")

    return catches, excluded, context_count


def main() -> None:
    etl_dir = Path(__file__).resolve().parent
    input_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else etl_dir / "output" / "step2_segmented.json"
    )
    output_path = etl_dir / "output" / "step3_parsed.json"

    if not input_path.exists():
        print(f"Error: Segmented file not found at {input_path}")
        print("Run step2_segment.py first.")
        sys.exit(1)

    raw_payload = json.loads(input_path.read_text(encoding="utf-8"))
    sessions = raw_payload.get("sessions", [])

    all_excluded: list[dict] = []
    total_catches = 0
    total_context = 0

    enriched_sessions: list[dict] = []
    for sess in sessions:
        catches, excluded, ctx_cnt = parse_session_catches(sess)
        total_catches += len(catches)
        total_context += ctx_cnt
        all_excluded.extend(excluded)
        enriched_sessions.append(
            {
                "temp_session_id": sess["temp_session_id"],
                "season": sess.get("season"),
                "lake_name": sess["lake_name"],
                "header_raw": sess.get("header_raw", ""),
                "start_time": sess["start_time"],
                "end_time": sess["end_time"],
                "notes": sess.get("notes", ""),
                "swim_stints": sess.get("swim_stints", []),
                "catches": catches,
            }
        )

    out_payload = {
        "step": 3,
        "session_count": len(enriched_sessions),
        "total_swim_stints": sum(len(s["swim_stints"]) for s in enriched_sessions),
        "total_catches": total_catches,
        "excluded_count": len(all_excluded),
        "context_lines_folded": total_context,
        "sessions": enriched_sessions,
        "excluded_items": all_excluded,
    }

    output_path.write_text(json.dumps(out_payload, indent=2), encoding="utf-8")
    print(f"Wrote parsed data to:  {output_path}")
    print(f"Sessions:              {out_payload['session_count']}")
    print(f"Swim stints:           {out_payload['total_swim_stints']}")
    print(f"Catches parsed:        {out_payload['total_catches']}")
    print(f"Excluded items:        {out_payload['excluded_count']}")
    print(f"Context lines folded:  {out_payload['context_lines_folded']}")
    print("\nSample first 5 parsed catches:")
    shown = 0
    for s in enriched_sessions:
        for c in s["catches"]:
            print(
                f"  • [{s['temp_session_id']}] {c['caught_at']} | {c['swim_name']} | "
                f"{c['rod']} | {c['carp_type']} | {c['weight_grams']}g | "
                f"bait={c['bait']} | rig={c['rig']} | "
                f"{c['moon_illumination_pct']}% {c['moon_phase']}"
            )
            shown += 1
            if shown >= 5:
                break
        if shown >= 5:
            break


if __name__ == "__main__":
    main()