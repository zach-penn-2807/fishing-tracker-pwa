/**
 * Local minute-precision ISO-8601 date/time helpers for overnight multi-day carp sessions.
 * Matches backend format_iso_minute() ("YYYY-MM-DDTHH:MM").
 */

const SHORT_MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

function pad2(n: number): string {
  return String(Math.trunc(n)).padStart(2, "0");
}

/** Return local minute-precision ISO string "YYYY-MM-DDTHH:MM". */
export function toLocalIsoMinute(date: Date = new Date()): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/** Split an ISO timestamp into [dateStr ("YYYY-MM-DD"), timeStr ("HH:MM")]. */
export function splitIsoDateAndTime(
  iso: string | null | undefined,
  fallbackNow: Date = new Date(),
): readonly [dateStr: string, timeStr: string] {
  if (iso) {
    const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(iso.trim());
    if (match && match[1] && match[2]) {
      return [match[1], match[2]] as const;
    }
    const parsed = new Date(iso);
    if (!Number.isNaN(parsed.getTime())) {
      const local = toLocalIsoMinute(parsed);
      return [local.slice(0, 10), local.slice(11, 16)] as const;
    }
  }
  const fallback = toLocalIsoMinute(fallbackNow);
  return [fallback.slice(0, 10), fallback.slice(11, 16)] as const;
}

/** Combine "YYYY-MM-DD" and "HH:MM" into canonical "YYYY-MM-DDTHH:MM". */
export function combineDateAndTime(dateStr: string, timeStr: string): string {
  const cleanDate = dateStr.trim();
  const cleanTime = timeStr.trim().slice(0, 5);
  return `${cleanDate}T${cleanTime}`;
}

/** Format an ISO timestamp into compact bankside "21 Dec • 19:40" (or "21 Dec 19:40"). */
export function formatShortDateTime(iso: string, separator = " • "): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso.trim());
  if (match && match[2] && match[3] && match[4] && match[5]) {
    const monthIdx = Number.parseInt(match[2], 10) - 1;
    const day = Number.parseInt(match[3], 10);
    const monthLabel = SHORT_MONTHS[monthIdx] ?? match[2];
    return `${day} ${monthLabel}${separator}${match[4]}:${match[5]}`;
  }
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  const monthLabel = SHORT_MONTHS[parsed.getMonth()] ?? pad2(parsed.getMonth() + 1);
  return `${parsed.getDate()} ${monthLabel}${separator}${pad2(parsed.getHours())}:${pad2(parsed.getMinutes())}`;
}

/** Extract 24h clock time "HH:MM" from an ISO timestamp. */
export function formatClockTime(iso: string): string {
  const match = /T(\d{2}):(\d{2})/.exec(iso.trim());
  if (match && match[1] && match[2]) {
    return `${match[1]}:${match[2]}`;
  }
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  return `${pad2(parsed.getHours())}:${pad2(parsed.getMinutes())}`;
}

/** Format a multi-day stint window such as "21 Dec 14:00 – 22 Dec 05:20" or "22 Dec 05:20 – Ongoing". */
export function formatStintRange(startIso: string, endIso: string | null): string {
  const startLabel = formatShortDateTime(startIso, " ");
  if (!endIso) {
    return `${startLabel} – Ongoing`;
  }
  return `${startLabel} – ${formatShortDateTime(endIso, " ")}`;
}
