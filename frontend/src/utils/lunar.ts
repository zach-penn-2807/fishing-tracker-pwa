/**
 * Offline lunar phase, illumination, and UTC moonrise/moonset astronomy utilities.
 * Exact illumination/phase port of src/utils/moon.py + suncalc UTC moonrise/moonset.
 */

import SunCalc from "suncalc";

export const SYNODIC_MONTH_DAYS = 29.53058867;
export const NEW_MOON_EPOCH_UTC_MS = Date.UTC(2000, 0, 6, 18, 14, 0);

export const MOON_PHASES = [
  "New Moon",
  "Waxing Crescent",
  "First Quarter",
  "Waxing Gibbous",
  "Full Moon",
  "Waning Gibbous",
  "Third Quarter",
  "Waning Crescent",
] as const;

export type MoonPhaseName = (typeof MOON_PHASES)[number];

export interface MoonDetails {
  readonly illumination_pct: number;
  readonly phase_name: MoonPhaseName;
  readonly age_days: number;
}

export interface MoonriseMoonset {
  readonly moonrise_at: string | null;
  readonly moonset_at: string | null;
}

function roundDecimal(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  const rounded = Math.round(value * factor) / factor;
  return Object.is(rounded, -0) ? 0 : rounded;
}

function toUtcDate(timestamp: Date | string): Date {
  if (timestamp instanceof Date) {
    if (Number.isNaN(timestamp.getTime())) {
      throw new Error("Invalid Date passed to lunar utility.");
    }
    return timestamp;
  }
  const trimmed = timestamp.trim();
  const hasZone = /([Zz]|[+-]\d{2}:\d{2})$/.test(trimmed);
  const parsed = new Date(hasZone ? trimmed : `${trimmed}Z`);
  if (Number.isNaN(parsed.getTime())) {
    throw new Error(`Invalid ISO timestamp passed to lunar utility: ${timestamp}`);
  }
  return parsed;
}

function formatUtcIso(dt: Date): string {
  const year = dt.getUTCFullYear();
  const month = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const day = String(dt.getUTCDate()).padStart(2, "0");
  const hours = String(dt.getUTCHours()).padStart(2, "0");
  const minutes = String(dt.getUTCMinutes()).padStart(2, "0");
  const seconds = String(dt.getUTCSeconds()).padStart(2, "0");
  return `${year}-${month}-${day}T${hours}:${minutes}:${seconds}Z`;
}

/** Return moon illumination percentage, phase name, and cycle age for a UTC timestamp. */
export function calculateMoonDetails(timestamp: Date | string = new Date()): MoonDetails {
  const dtUtc = toUtcDate(timestamp);
  const elapsedDays = (dtUtc.getTime() - NEW_MOON_EPOCH_UTC_MS) / 86_400_000;
  const ageDays =
    ((elapsedDays % SYNODIC_MONTH_DAYS) + SYNODIC_MONTH_DAYS) % SYNODIC_MONTH_DAYS;
  const fraction = ageDays / SYNODIC_MONTH_DAYS;

  const illuminationPct = roundDecimal(
    ((1.0 - Math.cos(2.0 * Math.PI * fraction)) / 2.0) * 100.0,
    1,
  );
  const bucketIndex = Math.floor(((fraction + 1.0 / 16.0) % 1.0) * 8.0);
  const phaseName = MOON_PHASES[bucketIndex] ?? "New Moon";

  return {
    illumination_pct: illuminationPct,
    phase_name: phaseName,
    age_days: roundDecimal(ageDays, 2),
  };
}

/** Return ISO-8601 UTC moonrise_at and moonset_at for a date and location (offline via suncalc). */
export function calculateMoonriseMoonset(
  timestamp: Date | string,
  latitude: number,
  longitude: number,
): MoonriseMoonset {
  if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) {
    throw new RangeError(`Latitude must be between -90 and 90, got ${latitude}.`);
  }
  if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) {
    throw new RangeError(`Longitude must be between -180 and 180, got ${longitude}.`);
  }

  const dtUtc = toUtcDate(timestamp);
  const utcDay = new Date(
    Date.UTC(dtUtc.getUTCFullYear(), dtUtc.getUTCMonth(), dtUtc.getUTCDate(), 0, 0, 0),
  );
  const times = SunCalc.getMoonTimes(utcDay, latitude, longitude, true);

  const riseIso =
    times.rise instanceof Date && !Number.isNaN(times.rise.getTime())
      ? formatUtcIso(times.rise)
      : null;
  const setIso =
    times.set instanceof Date && !Number.isNaN(times.set.getTime())
      ? formatUtcIso(times.set)
      : null;

  return {
    moonrise_at: riseIso,
    moonset_at: setIso,
  };
}

/** Format moon data consistently for badges and analytics labels. */
export function formatMoonLabel(illuminationPct: number, phaseName: string): string {
  return `${illuminationPct.toFixed(1)}% (${phaseName})`;
}

/** Format a UTC ISO lunar event timestamp as 'HH:MM UTC' or '—' when absent. */
export function formatLunarTimeUtc(isoTimestamp: string | null | undefined): string {
  if (!isoTimestamp) {
    return "—";
  }
  try {
    const dt = toUtcDate(isoTimestamp);
    const hh = String(dt.getUTCHours()).padStart(2, "0");
    const mm = String(dt.getUTCMinutes()).padStart(2, "0");
    return `${hh}:${mm} UTC`;
  } catch {
    return "—";
  }
}
