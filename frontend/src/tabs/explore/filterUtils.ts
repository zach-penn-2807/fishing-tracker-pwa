/**
 * Pure filter state, Ask Your Logbook pill parsing, removable badge builders,
 * and typed GET /api/catches query parameter serialization.
 *
 * Strictly preserves canonical integer grams (minGrams / maxGrams) on the wire.
 */

import type { CarpType, CatchSortBy, RodPosition } from "../../api/client";
import {
  formatWeight,
  kgToGrams,
  lbOzToGrams,
  type WeightUnit,
} from "../../utils/formatting";
import { MOON_PHASES } from "../../utils/lunar";

export { MOON_PHASES };

export const UK_SEASONS = ["Spring", "Summer", "Autumn", "Winter"] as const;
export type UkSeason = (typeof UK_SEASONS)[number];

export const PRESSURE_TRENDS = ["Rising", "Falling", "Steady"] as const;
export type PressureTrend = (typeof PRESSURE_TRENDS)[number];

export const WIND_DIRECTIONS = [
  "N",
  "NE",
  "E",
  "SE",
  "S",
  "SW",
  "W",
  "NW",
] as const;
export type WindDirection = (typeof WIND_DIRECTIONS)[number];

export const WEIGHT_PRESET_20LB_GRAMS = lbOzToGrams(20, 0); // 9072
export const WEIGHT_PRESET_30LB_GRAMS = lbOzToGrams(30, 0); // 13608
export const WEIGHT_PRESET_9KG_GRAMS = kgToGrams(9); // 9000
export const WEIGHT_PRESET_13_6KG_GRAMS = kgToGrams(13.6); // 13600

export interface CompoundFilterState {
  readonly lakes: string[];
  readonly swims: string[];
  readonly carpTypes: CarpType[];
  readonly rods: RodPosition[];
  readonly baits: string[];
  readonly rigs: string[];
  readonly seasons: string[];
  readonly moonPhases: string[];
  readonly pressureTrends: string[];
  readonly windDirections: string[];
  readonly minGrams: number | null;
  readonly maxGrams: number | null;
  readonly dateFrom: string;
  readonly dateTo: string;
  readonly hasPhotoOnly: boolean;
}

export interface ActiveFilterBadge {
  readonly id: string;
  readonly label: string;
  readonly remove: (prev: CompoundFilterState) => CompoundFilterState;
}

export interface CatchesQueryParams {
  lake_name?: string[];
  swim_name?: string[];
  carp_type?: CarpType[];
  rod?: RodPosition[];
  bait?: string[];
  rig?: string[];
  season?: string[];
  moon_phase?: string[];
  pressure_trend?: string[];
  wind_direction?: string[];
  min_grams?: number;
  max_grams?: number;
  date_from?: string;
  date_to?: string;
  inclusive_weight: boolean;
  has_photo?: boolean;
  sort_by: CatchSortBy;
  limit: number;
  offset: number;
}

export function createEmptyFilterState(): CompoundFilterState {
  return {
    lakes: [],
    swims: [],
    carpTypes: [],
    rods: [],
    baits: [],
    rigs: [],
    seasons: [],
    moonPhases: [],
    pressureTrends: [],
    windDirections: [],
    minGrams: null,
    maxGrams: null,
    dateFrom: "",
    dateTo: "",
    hasPhotoOnly: false,
  };
}

export function toggleStringSelection<T extends string>(
  list: readonly T[],
  value: T,
): T[] {
  const exists = list.some((item) => item === value);
  if (exists) {
    return list.filter((item) => item !== value);
  }
  return [...list, value];
}

function appendUniqueCaseInsensitive(list: string[], rawValue: string): void {
  const cleaned = rawValue.trim();
  if (!cleaned) {
    return;
  }
  const key = cleaned.toLowerCase();
  if (!list.some((item) => item.toLowerCase() === key)) {
    list.push(cleaned);
  }
}

function canonicalLookup(
  raw: string,
  allowed: readonly string[],
): string | null {
  const key = raw.trim().toLowerCase();
  return allowed.find((item) => item.toLowerCase() === key) ?? null;
}

function parseWeightThresholdGrams(rawExpression: string): number | null {
  const match = /^([0-9]+(?:\.[0-9]+)?)\s*(lb|lbs|kg)$/i.exec(
    rawExpression.trim(),
  );
  if (!match || !match[1] || !match[2]) {
    return null;
  }
  const num = Number.parseFloat(match[1]);
  if (!Number.isFinite(num) || num < 0) {
    return null;
  }
  return match[2].toLowerCase() === "kg" ? kgToGrams(num) : lbOzToGrams(num, 0);
}

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Parse human-readable filter pills emitted by src/utils/nlq_engine.py's
 * build_active_filter_pills() into structured CompoundFilterState.
 * Safely ignores unrecognized or malformed pills.
 */
export function parseAskFilterPills(
  pills: readonly string[],
): CompoundFilterState {
  const state = createEmptyFilterState();
  let minGrams: number | null = null;
  let maxGrams: number | null = null;
  let dateFrom = "";
  let dateTo = "";

  for (const rawPill of pills) {
    if (typeof rawPill !== "string") {
      continue;
    }
    const colonIdx = rawPill.indexOf(":");
    if (colonIdx <= 0) {
      continue;
    }
    const key = rawPill.slice(0, colonIdx).trim().toLowerCase();
    const val = rawPill.slice(colonIdx + 1).trim();
    if (!val) {
      continue;
    }

    switch (key) {
      case "lake":
        appendUniqueCaseInsensitive(state.lakes, val);
        break;
      case "swim":
        appendUniqueCaseInsensitive(state.swims, val);
        break;
      case "variety":
      case "species":
      case "carp type": {
        const canonical = canonicalLookup(val, ["Mirror", "Common"]) as CarpType | null;
        if (canonical && !state.carpTypes.includes(canonical)) {
          state.carpTypes.push(canonical);
        }
        break;
      }
      case "rod": {
        const canonical = canonicalLookup(val, [
          "Left",
          "Middle",
          "Right",
        ]) as RodPosition | null;
        if (canonical && !state.rods.includes(canonical)) {
          state.rods.push(canonical);
        }
        break;
      }
      case "bait":
        appendUniqueCaseInsensitive(state.baits, val);
        break;
      case "rig":
        appendUniqueCaseInsensitive(state.rigs, val);
        break;
      case "season": {
        const canonical = canonicalLookup(val, UK_SEASONS);
        if (canonical) {
          appendUniqueCaseInsensitive(state.seasons, canonical);
        }
        break;
      }
      case "moon": {
        const canonical = canonicalLookup(val, MOON_PHASES);
        if (canonical) {
          appendUniqueCaseInsensitive(state.moonPhases, canonical);
        }
        break;
      }
      case "pressure": {
        const canonical = canonicalLookup(val, PRESSURE_TRENDS);
        if (canonical) {
          appendUniqueCaseInsensitive(state.pressureTrends, canonical);
        }
        break;
      }
      case "wind": {
        const canonical = canonicalLookup(val, WIND_DIRECTIONS);
        if (canonical) {
          appendUniqueCaseInsensitive(state.windDirections, canonical);
        }
        break;
      }
      case "weight": {
        if (val.startsWith("≥") || val.startsWith(">=")) {
          const parsed = parseWeightThresholdGrams(
            val.replace(/^(≥|>=)\s*/, ""),
          );
          if (parsed !== null) {
            minGrams = parsed;
          }
        } else if (val.startsWith("≤") || val.startsWith("<=")) {
          const parsed = parseWeightThresholdGrams(
            val.replace(/^(≤|<=)\s*/, ""),
          );
          if (parsed !== null) {
            maxGrams = parsed;
          }
        }
        break;
      }
      case "dates": {
        const rangeMatch = /^(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})$/i.exec(
          val,
        );
        if (rangeMatch?.[1] && rangeMatch[2]) {
          dateFrom = rangeMatch[1];
          dateTo = rangeMatch[2];
        }
        break;
      }
      case "from": {
        if (ISO_DATE_RE.test(val)) {
          dateFrom = val;
        }
        break;
      }
      case "to": {
        if (ISO_DATE_RE.test(val)) {
          dateTo = val;
        }
        break;
      }
      default:
        // Safely ignore unknown pill labels
        break;
    }
  }

  return {
    ...state,
    minGrams,
    maxGrams,
    dateFrom,
    dateTo,
  };
}

export function countActiveFilters(state: CompoundFilterState): number {
  let count =
    state.lakes.length +
    state.swims.length +
    state.carpTypes.length +
    state.rods.length +
    state.baits.length +
    state.rigs.length +
    state.seasons.length +
    state.moonPhases.length +
    state.pressureTrends.length +
    state.windDirections.length;

  if (state.minGrams !== null) count += 1;
  if (state.maxGrams !== null) count += 1;
  if (state.dateFrom.trim()) count += 1;
  if (state.dateTo.trim()) count += 1;
  if (state.hasPhotoOnly) count += 1;
  return count;
}

export function buildActiveFilterBadges(
  state: CompoundFilterState,
  weightUnit: WeightUnit,
): ActiveFilterBadge[] {
  const badges: ActiveFilterBadge[] = [];

  for (const lake of state.lakes) {
    badges.push({
      id: `lake:${lake}`,
      label: `Lake: ${lake}`,
      remove: (prev) => ({
        ...prev,
        lakes: prev.lakes.filter((item) => item !== lake),
      }),
    });
  }
  for (const swim of state.swims) {
    badges.push({
      id: `swim:${swim}`,
      label: `Swim: ${swim}`,
      remove: (prev) => ({
        ...prev,
        swims: prev.swims.filter((item) => item !== swim),
      }),
    });
  }
  for (const carp of state.carpTypes) {
    badges.push({
      id: `carp:${carp}`,
      label: `Variety: ${carp}`,
      remove: (prev) => ({
        ...prev,
        carpTypes: prev.carpTypes.filter((item) => item !== carp),
      }),
    });
  }
  for (const rod of state.rods) {
    badges.push({
      id: `rod:${rod}`,
      label: `Rod: ${rod}`,
      remove: (prev) => ({
        ...prev,
        rods: prev.rods.filter((item) => item !== rod),
      }),
    });
  }
  for (const bait of state.baits) {
    badges.push({
      id: `bait:${bait}`,
      label: `Bait: ${bait}`,
      remove: (prev) => ({
        ...prev,
        baits: prev.baits.filter((item) => item !== bait),
      }),
    });
  }
  for (const rig of state.rigs) {
    badges.push({
      id: `rig:${rig}`,
      label: `Rig: ${rig}`,
      remove: (prev) => ({
        ...prev,
        rigs: prev.rigs.filter((item) => item !== rig),
      }),
    });
  }
  for (const season of state.seasons) {
    badges.push({
      id: `season:${season}`,
      label: `Season: ${season}`,
      remove: (prev) => ({
        ...prev,
        seasons: prev.seasons.filter((item) => item !== season),
      }),
    });
  }
  for (const moon of state.moonPhases) {
    badges.push({
      id: `moon:${moon}`,
      label: `Moon: ${moon}`,
      remove: (prev) => ({
        ...prev,
        moonPhases: prev.moonPhases.filter((item) => item !== moon),
      }),
    });
  }
  for (const pressure of state.pressureTrends) {
    badges.push({
      id: `pressure:${pressure}`,
      label: `Pressure: ${pressure}`,
      remove: (prev) => ({
        ...prev,
        pressureTrends: prev.pressureTrends.filter((item) => item !== pressure),
      }),
    });
  }
  for (const wind of state.windDirections) {
    badges.push({
      id: `wind:${wind}`,
      label: `Wind: ${wind}`,
      remove: (prev) => ({
        ...prev,
        windDirections: prev.windDirections.filter((item) => item !== wind),
      }),
    });
  }
  if (state.minGrams !== null) {
    badges.push({
      id: "minGrams",
      label: `Min: ${formatWeight(state.minGrams, weightUnit, false)}`,
      remove: (prev) => ({ ...prev, minGrams: null }),
    });
  }
  if (state.maxGrams !== null) {
    badges.push({
      id: "maxGrams",
      label: `Max: ${formatWeight(state.maxGrams, weightUnit, false)}`,
      remove: (prev) => ({ ...prev, maxGrams: null }),
    });
  }
  if (state.dateFrom.trim()) {
    badges.push({
      id: "dateFrom",
      label: `From: ${state.dateFrom.trim()}`,
      remove: (prev) => ({ ...prev, dateFrom: "" }),
    });
  }
  if (state.dateTo.trim()) {
    badges.push({
      id: "dateTo",
      label: `To: ${state.dateTo.trim()}`,
      remove: (prev) => ({ ...prev, dateTo: "" }),
    });
  }
  if (state.hasPhotoOnly) {
    badges.push({
      id: "hasPhotoOnly",
      label: "Photos Only",
      remove: (prev) => ({ ...prev, hasPhotoOnly: false }),
    });
  }

  return badges;
}

export function buildCatchesQueryParams(
  state: CompoundFilterState,
  options: {
    readonly sortBy: CatchSortBy;
    readonly limit: number;
    readonly offset: number;
  },
): CatchesQueryParams {
  const query: CatchesQueryParams = {
    inclusive_weight: true,
    sort_by: options.sortBy,
    limit: options.limit,
    offset: options.offset,
  };

  if (state.lakes.length > 0) query.lake_name = [...state.lakes];
  if (state.swims.length > 0) query.swim_name = [...state.swims];
  if (state.carpTypes.length > 0) query.carp_type = [...state.carpTypes];
  if (state.rods.length > 0) query.rod = [...state.rods];
  if (state.baits.length > 0) query.bait = [...state.baits];
  if (state.rigs.length > 0) query.rig = [...state.rigs];
  if (state.seasons.length > 0) query.season = [...state.seasons];
  if (state.moonPhases.length > 0) query.moon_phase = [...state.moonPhases];
  if (state.pressureTrends.length > 0) {
    query.pressure_trend = [...state.pressureTrends];
  }
  if (state.windDirections.length > 0) {
    query.wind_direction = [...state.windDirections];
  }
  if (state.minGrams !== null) query.min_grams = Math.trunc(state.minGrams);
  if (state.maxGrams !== null) query.max_grams = Math.trunc(state.maxGrams);
  if (state.dateFrom.trim()) query.date_from = state.dateFrom.trim();
  if (state.dateTo.trim()) query.date_to = state.dateTo.trim();
  if (state.hasPhotoOnly) query.has_photo = true;

  return query;
}
