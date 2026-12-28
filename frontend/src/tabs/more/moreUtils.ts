/**
 * Pure, headless helper functions for Tab 5 (`More` — Lake Locations, Weather Backfill,
 * v2.0/v2.1 JSON Export/Import Wizard, and Owner Access lockout countdowns).
 */

import type {
  AnomalyEditDTO,
  AnomalyFlagDTO,
  FlaggedCatchMatchDTO,
} from "../../api/client";

export type AnomalyEntityType = AnomalyEditDTO["entity_type"];

/** Exact mirror of editable targets in `src/services/transfer_service.py:apply_anomaly_edits`. */
export const EDITABLE_ANOMALY_FIELDS: Readonly<Record<string, readonly string[]>> = {
  session: ["start_time", "end_time", "lake_name", "notes"],
  stint: ["swim_name", "started_at", "ended_at"],
  catch: ["caught_at", "swim_name", "rod", "carp_type"],
};

export interface BackfillStats {
  readonly totalCatches: number;
  readonly missingCount: number;
  readonly enrichedCount: number;
  readonly percentEnriched: number;
}

export interface ExportFilterValues {
  readonly lakeName?: string | null;
  readonly fromDate?: string | null;
  readonly toDate?: string | null;
  readonly backup?: boolean;
}

/** Format privacy-rounded (~1.1 km) coordinates into compact bankside display text. */
export function formatApproxCoords(latitude: number, longitude: number): string {
  const latDir = latitude >= 0 ? "N" : "S";
  const lonDir = longitude >= 0 ? "E" : "W";
  return `${Math.abs(latitude).toFixed(2)}° ${latDir}, ${Math.abs(longitude).toFixed(2)}° ${lonDir} • ~1 km`;
}

/** Compute honest catch-based weather backfill progress (safe when totalCatches === 0). */
export function computeBackfillStats(
  catchCount: number,
  missingWeatherCount: number,
): BackfillStats {
  const totalCatches = Math.max(0, Math.trunc(Number.isFinite(catchCount) ? catchCount : 0));
  const rawMissing = Math.max(
    0,
    Math.trunc(Number.isFinite(missingWeatherCount) ? missingWeatherCount : 0),
  );
  const missingCount = Math.min(totalCatches, rawMissing);
  const enrichedCount = Math.max(0, totalCatches - missingCount);
  const percentEnriched =
    totalCatches === 0 ? 0 : Math.round((enrichedCount / totalCatches) * 100);
  return { totalCatches, missingCount, enrichedCount, percentEnriched };
}

/** Validate optional export date range bounds (YYYY-MM-DD). Returns an error message or null. */
export function validateExportDateRange(
  fromDate: string,
  toDate: string,
): string | null {
  const fromClean = fromDate.trim();
  const toClean = toDate.trim();
  if (fromClean && toClean && fromClean > toClean) {
    return "From date cannot be later than To date.";
  }
  return null;
}

/** Build URL query parameters for GET /api/transfer/export. */
export function buildExportQueryParams(filters: ExportFilterValues): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.backup) {
    params.set("backup", "true");
    return params;
  }

  const lake = filters.lakeName?.trim() ?? "";
  if (lake && lake.toLowerCase() !== "all" && lake.toLowerCase() !== "all lakes") {
    params.set("lake_name", lake);
  }

  const fromDt = filters.fromDate?.trim() ?? "";
  if (fromDt) {
    params.set("from_dt", fromDt);
  }

  const toDt = filters.toDate?.trim() ?? "";
  if (toDt) {
    params.set("to_dt", toDt);
  }

  return params;
}

/** Safely extract the download filename from a Content-Disposition header. */
export function extractDownloadFilename(
  contentDisposition: string | null,
  fallback = "carp_radar_backup.json",
): string {
  if (!contentDisposition) {
    return fallback;
  }
  const utf8Match = /filename\*\s*=\s*UTF-8''([^;\s]+)/i.exec(contentDisposition);
  if (utf8Match?.[1]) {
    try {
      const decoded = decodeURIComponent(utf8Match[1]).trim().replace(/["\\/]/g, "");
      if (decoded) {
        return decoded;
      }
    } catch {
      // Fall through to standard filename parameter.
    }
  }
  const quotedMatch = /filename\s*=\s*"([^"]+)"/i.exec(contentDisposition);
  if (quotedMatch?.[1]) {
    const cleaned = quotedMatch[1].trim().replace(/[\\/]/g, "");
    if (cleaned) {
      return cleaned;
    }
  }
  const bareMatch = /filename\s*=\s*([^;\s]+)/i.exec(contentDisposition);
  if (bareMatch?.[1]) {
    const cleaned = bareMatch[1].trim().replace(/["\\/]/g, "");
    if (cleaned) {
      return cleaned;
    }
  }
  return fallback;
}

/** Build a stable React/dictionary key for an anomaly flag. */
export function anomalyKey(
  flag: Pick<AnomalyFlagDTO, "entity_type" | "ref_id" | "field_name">,
): string {
  return `${flag.entity_type}::${flag.ref_id}::${flag.field_name}`;
}

/** Return true only for fields that `transfer_service.apply_anomaly_edits()` actually applies. */
export function isEditableAnomalyField(entityType: string, fieldName: string): boolean {
  const allowed = EDITABLE_ANOMALY_FIELDS[entityType];
  if (!allowed) {
    return false;
  }
  return allowed.includes(fieldName);
}

/** Build the edits[] payload containing only editable anomalies whose value changed. */
export function buildAnomalyEditsPayload(
  anomalies: readonly AnomalyFlagDTO[],
  draftValues: Readonly<Record<string, string>>,
): AnomalyEditDTO[] {
  const edits: AnomalyEditDTO[] = [];
  for (const flag of anomalies) {
    if (!isEditableAnomalyField(flag.entity_type, flag.field_name)) {
      continue;
    }
    const key = anomalyKey(flag);
    if (!(key in draftValues)) {
      continue;
    }
    const nextValue = draftValues[key] ?? "";
    if (nextValue !== flag.current_value) {
      edits.push({
        entity_type: flag.entity_type as AnomalyEntityType,
        ref_id: flag.ref_id,
        field_name: flag.field_name,
        value: nextValue,
      });
    }
  }
  return edits;
}

/**
 * Convert per-catch duplicate skip selections into `deflagged_catch_refs[]`.
 * Default is `true` (keep flagged catch skipped as duplicate).
 * Explicitly unchecked (`false`) adds that catch's `catch_ref` so the backend imports it anyway.
 */
export function resolveDeflaggedCatchRefs(
  flaggedMatches: readonly FlaggedCatchMatchDTO[],
  skipMap: Readonly<Record<string, boolean>>,
): string[] {
  const deflagged: string[] = [];
  for (const match of flaggedMatches) {
    if (skipMap[match.catch_ref] === false) {
      deflagged.push(match.catch_ref);
    }
  }
  return deflagged;
}

/** Safely parse an uploaded JSON bundle text, ensuring the root value is a plain object. */
export function parseUploadedJsonBundle(
  rawText: string,
): { ok: true; payload: Record<string, unknown> } | { ok: false; error: string } {
  const trimmed = rawText.trim();
  if (!trimmed) {
    return {
      ok: false,
      error: "Selected JSON file is empty. Choose a valid Carp Radar v2.0 / v2.1 bundle.",
    };
  }
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {
        ok: false,
        error: "Root JSON must be an object (expected a Carp Radar v2.0 / v2.1 bundle).",
      };
    }
    return { ok: true, payload: parsed as Record<string, unknown> };
  } catch (err) {
    const reason = err instanceof Error && err.message ? ` (${err.message})` : "";
    return {
      ok: false,
      error: `Malformed JSON file${reason}. Expected a valid Carp Radar v2.0 / v2.1 bundle.`,
    };
  }
}

/** Format remaining lockout seconds as compact `Xm YYs` or `Xs`. */
export function formatLockoutCountdown(seconds: number): string {
  const clamped = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  if (mins > 0) {
    return `${mins}m ${String(secs).padStart(2, "0")}s`;
  }
  return `${secs}s`;
}
