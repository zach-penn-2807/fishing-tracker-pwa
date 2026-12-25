/**
 * Pure weight conversion, duration, and carp ratio formatting helpers.
 * Exact TypeScript parity port of src/utils/formatting.py.
 */

export const GRAMS_PER_OZ = 28.349523125;
export const OZ_PER_LB = 16;

export type WeightUnit = "lb" | "kg";

export const DEFAULT_WEIGHT_UNIT: WeightUnit = "lb";
export const VALID_WEIGHT_UNITS: readonly WeightUnit[] = ["lb", "kg"] as const;

/** Python-compatible round-half-to-even for deterministic decimal parity. */
function roundHalfToEven(value: number, decimals = 0): number {
  const factor = 10 ** decimals;
  const scaled = value * factor;
  const floored = Math.floor(scaled);
  const diff = scaled - floored;
  const eps = 1e-12;

  let rounded: number;
  if (Math.abs(diff - 0.5) <= eps) {
    rounded = floored % 2 === 0 ? floored : floored + 1;
  } else {
    rounded = Math.round(scaled);
  }
  const result = rounded / factor;
  return Object.is(result, -0) ? 0 : result;
}

function gcd(a: number, b: number): number {
  let x = Math.abs(Math.trunc(a));
  let y = Math.abs(Math.trunc(b));
  while (y !== 0) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

/** Return a valid weight unit ('lb' or 'kg'), defaulting safely to 'lb'. */
export function normalizeWeightUnit(unit: string | null | undefined): WeightUnit {
  if (typeof unit === "string" && unit.trim().toLowerCase() === "kg") {
    return "kg";
  }
  return DEFAULT_WEIGHT_UNIT;
}

/** Convert UK pounds and ounces to canonical integer grams. */
export function lbOzToGrams(pounds: number, ounces = 0): number {
  const totalOz = pounds * OZ_PER_LB + ounces;
  return Math.trunc(roundHalfToEven(totalOz * GRAMS_PER_OZ, 0));
}

/** Convert kilograms to canonical integer grams. */
export function kgToGrams(kilograms: number): number {
  return Math.trunc(roundHalfToEven(kilograms * 1000.0, 0));
}

/** Convert integer grams to [pounds, wholeOunces], carrying 16 oz -> +1 lb. */
export function gramsToLbOz(grams: number): readonly [pounds: number, ounces: number] {
  const totalOz = Math.trunc(roundHalfToEven(grams / GRAMS_PER_OZ, 0));
  const pounds = Math.floor(totalOz / OZ_PER_LB);
  const ounces = totalOz - pounds * OZ_PER_LB;
  return [pounds, ounces] as const;
}

/** Convert integer grams to kilograms rounded to 2 decimal places. */
export function gramsToKg(grams: number): number {
  return roundHalfToEven(grams / 1000.0, 2);
}

/** Format integer grams with either UK lb/oz or kg first. */
export function formatWeight(
  grams: number,
  primaryUnit: string = DEFAULT_WEIGHT_UNIT,
  showSecondary = true,
): string {
  const unit = normalizeWeightUnit(primaryUnit);
  const [lbs, oz] = gramsToLbOz(grams);
  const kg = gramsToKg(grams);
  const lbStr = `${lbs} lb ${oz} oz`;
  const kgStr = `${kg.toFixed(2)} kg`;

  if (unit === "kg") {
    return showSecondary ? `${kgStr} (${lbStr})` : kgStr;
  }
  return showSecondary ? `${lbStr} (${kgStr})` : lbStr;
}

function parseIsoTimestamp(iso: string): Date {
  const trimmed = iso.trim();
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) {
    throw new Error(`Invalid ISO timestamp: ${iso}`);
  }
  return parsed;
}

/** Format elapsed duration between ISO timestamps as 'Xh Ym'. */
export function formatDuration(
  startIso: string,
  endIso: string | null = null,
  now: Date = new Date(),
): string {
  const startDt = parseIsoTimestamp(startIso);
  const endDt = endIso ? parseIsoTimestamp(endIso) : now;
  const totalSeconds = (endDt.getTime() - startDt.getTime()) / 1000;
  const totalMinutes = Math.max(0, Math.floor(totalSeconds / 60));
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return `${hours}h ${minutes}m`;
}

function formatClockHHMM(iso: string): string {
  const match = /T(\d{2}):(\d{2})/.exec(iso.trim());
  if (match && match[1] && match[2]) {
    return `${match[1]}:${match[2]}`;
  }
  const dt = parseIsoTimestamp(iso);
  const hh = String(dt.getHours()).padStart(2, "0");
  const mm = String(dt.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

/** Format a swim stint window like '12:00 – 13:00' or '12:00 – Ongoing'. */
export function formatTimeWindow(
  startIso: string,
  endIso: string | null = null,
): string {
  const startStr = formatClockHHMM(startIso);
  const endStr = endIso ? formatClockHHMM(endIso) : "Ongoing";
  return `${startStr} – ${endStr}`;
}

/** Format Mirror vs. Common share, simplified ratio, and raw counts. */
export function formatCarpRatio(mirrorCount: number, commonCount: number): string {
  const total = mirrorCount + commonCount;
  if (total === 0) {
    return "0% Mirror / 0% Common (0M / 0C)";
  }
  const mirrorPct = Math.trunc(roundHalfToEven((mirrorCount / total) * 100, 0));
  const commonPct = 100 - mirrorPct;
  const divisor = mirrorCount && commonCount ? gcd(mirrorCount, commonCount) : 1;
  const mRatio = Math.trunc(mirrorCount / divisor);
  const cRatio = Math.trunc(commonCount / divisor);
  return `${mirrorPct}% Mirror / ${commonPct}% Common (${mRatio}:${cRatio} • ${mirrorCount}M / ${commonCount}C)`;
}
