import { describe, expect, it } from "vitest";
import type { AnomalyFlagDTO, FlaggedCatchMatchDTO } from "../../../api/client";
import {
  anomalyKey,
  buildAnomalyEditsPayload,
  buildExportQueryParams,
  computeBackfillStats,
  extractDownloadFilename,
  formatApproxCoords,
  formatLockoutCountdown,
  isEditableAnomalyField,
  parseUploadedJsonBundle,
  resolveDeflaggedCatchRefs,
  validateExportDateRange,
} from "../moreUtils";

describe("moreUtils", () => {
  it("formats privacy-rounded coordinates and computes honest catch-based backfill stats", () => {
    expect(formatApproxCoords(52.04, -0.76)).toBe("52.04° N, 0.76° W • ~1 km");
    expect(formatApproxCoords(-33.86, 151.2)).toBe("33.86° S, 151.20° E • ~1 km");

    expect(computeBackfillStats(0, 0)).toEqual({
      totalCatches: 0,
      missingCount: 0,
      enrichedCount: 0,
      percentEnriched: 0,
    });
    expect(computeBackfillStats(20, 5)).toEqual({
      totalCatches: 20,
      missingCount: 5,
      enrichedCount: 15,
      percentEnriched: 75,
    });
    expect(computeBackfillStats(10, 25)).toEqual({
      totalCatches: 10,
      missingCount: 10,
      enrichedCount: 0,
      percentEnriched: 0,
    });
  });

  it("validates export date ranges, builds export query params, and extracts filenames", () => {
    expect(validateExportDateRange("", "")).toBeNull();
    expect(validateExportDateRange("2026-06-01", "2026-06-10")).toBeNull();
    expect(validateExportDateRange("2026-06-10", "2026-06-10")).toBeNull();
    expect(validateExportDateRange("2026-06-12", "2026-06-10")).toBe(
      "From date cannot be later than To date.",
    );

    expect(
      buildExportQueryParams({ lakeName: "All", fromDate: "", toDate: "" }).toString(),
    ).toBe("");
    expect(
      buildExportQueryParams({
        lakeName: "Pit 2",
        fromDate: "2026-06-01",
        toDate: "2026-06-30",
      }).toString(),
    ).toBe("lake_name=Pit+2&from_dt=2026-06-01&to_dt=2026-06-30");
    expect(
      buildExportQueryParams({
        lakeName: "Pit 2",
        fromDate: "2026-06-01",
        toDate: "2026-06-30",
        backup: true,
      }).toString(),
    ).toBe("backup=true");

    expect(
      extractDownloadFilename('attachment; filename="fishing_live_backup_20261228.json"'),
    ).toBe("fishing_live_backup_20261228.json");
    expect(extractDownloadFilename("attachment; filename=test.json")).toBe("test.json");
    expect(extractDownloadFilename(null, "fallback.json")).toBe("fallback.json");
  });

  it("mirrors backend editable anomaly fields and skips read-only flags like temp_stint_id", () => {
    expect(isEditableAnomalyField("stint", "swim_name")).toBe(true);
    expect(isEditableAnomalyField("session", "end_time")).toBe(true);
    expect(isEditableAnomalyField("catch", "carp_type")).toBe(true);
    expect(isEditableAnomalyField("catch", "rod")).toBe(true);
    expect(isEditableAnomalyField("catch", "temp_stint_id")).toBe(false);
    expect(isEditableAnomalyField("unknown", "swim_name")).toBe(false);

    const anomalies: AnomalyFlagDTO[] = [
      {
        level: "warning",
        entity_type: "stint",
        ref_id: "sess_001_stint_01",
        field_name: "swim_name",
        message: "Unknown Swim",
        current_value: "Unknown Swim",
      },
      {
        level: "warning",
        entity_type: "catch",
        ref_id: "sess_001_catch_01",
        field_name: "temp_stint_id",
        message: "Unknown stint ref",
        current_value: "bad_ref",
      },
      {
        level: "warning",
        entity_type: "session",
        ref_id: "sess_001",
        field_name: "end_time",
        message: "Short session",
        current_value: "2026-06-01T10:00",
      },
    ];

    const drafts: Record<string, string> = {
      [anomalyKey(anomalies[0]!)]: "The Point",
      [anomalyKey(anomalies[1]!)]: "ignored_edit",
      [anomalyKey(anomalies[2]!)]: "2026-06-01T10:00", // unchanged
    };

    expect(buildAnomalyEditsPayload(anomalies, drafts)).toEqual([
      {
        entity_type: "stint",
        ref_id: "sess_001_stint_01",
        field_name: "swim_name",
        value: "The Point",
      },
    ]);
  });

  it("maps per-catch 4-field duplicate skip toggles into deflagged_catch_refs[]", () => {
    const matches: FlaggedCatchMatchDTO[] = [
      {
        catch_ref: "sess_001_catch_01",
        temp_session_id: "sess_001",
        temp_stint_id: "sess_001_stint_01",
        match_key: ["2026-06-01T12:00", 14175, "Mirror", "Left"],
        reason: "existing_db",
        caught_at: "2026-06-01T12:00",
        carp_type: "Mirror",
        weight_grams: 14175,
        rod: "Left",
        lake_name: "Pit 2",
        swim_name: "The Point",
      },
      {
        catch_ref: "sess_001_catch_02",
        temp_session_id: "sess_001",
        temp_stint_id: "sess_001_stint_01",
        match_key: ["2026-06-01T13:00", 10200, "Common", "Right"],
        reason: "in_file",
        caught_at: "2026-06-01T13:00",
        carp_type: "Common",
        weight_grams: 10200,
        rod: "Right",
        lake_name: "Pit 2",
        swim_name: "Becks",
      },
    ];

    expect(resolveDeflaggedCatchRefs(matches, {})).toEqual([]);
    expect(
      resolveDeflaggedCatchRefs(matches, {
        sess_001_catch_01: false,
        sess_001_catch_02: true,
      }),
    ).toEqual(["sess_001_catch_01"]);
  });

  it("rejects empty, malformed, and non-object JSON uploads and formats lockout countdowns", () => {
    expect(parseUploadedJsonBundle("")).toMatchObject({ ok: false });
    expect(parseUploadedJsonBundle("{bad json")).toMatchObject({ ok: false });
    expect(parseUploadedJsonBundle("[1, 2, 3]")).toMatchObject({ ok: false });
    expect(parseUploadedJsonBundle('{"format_version":"2.1","sessions":[]}')).toEqual({
      ok: true,
      payload: { format_version: "2.1", sessions: [] },
    });

    expect(formatLockoutCountdown(0)).toBe("0s");
    expect(formatLockoutCountdown(45)).toBe("45s");
    expect(formatLockoutCountdown(125)).toBe("2m 05s");
  });
});
