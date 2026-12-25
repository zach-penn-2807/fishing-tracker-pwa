import { describe, expect, it } from "vitest";
import {
  calculateMoonDetails,
  calculateMoonriseMoonset,
  formatLunarTimeUtc,
  formatMoonLabel,
} from "../lunar";

describe("lunar.ts — offline moon phase parity with src/utils/moon.py + suncalc", () => {
  it("matches Python calculate_moon_details golden vectors across epochs and phases", () => {
    expect(calculateMoonDetails("2000-01-06T18:14:00Z")).toEqual({
      illumination_pct: 0.0,
      phase_name: "New Moon",
      age_days: 0.0,
    });

    expect(calculateMoonDetails("2026-05-20T12:00:00Z")).toEqual({
      illumination_pct: 15.2,
      phase_name: "Waxing Crescent",
      age_days: 3.77,
    });

    expect(calculateMoonDetails("2026-06-30T00:00:00Z")).toEqual({
      illumination_pct: 100.0,
      phase_name: "Full Moon",
      age_days: 14.74,
    });

    expect(calculateMoonDetails("2026-12-25T14:00:00Z")).toEqual({
      illumination_pct: 97.9,
      phase_name: "Full Moon",
      age_days: 16.14,
    });

    // Dates before the Jan 2000 epoch must wrap cleanly using positive modulo
    expect(calculateMoonDetails("1999-12-25T00:00:00Z")).toEqual({
      illumination_pct: 95.5,
      phase_name: "Waning Gibbous",
      age_days: 16.77,
    });
  });

  it("formats moon labels and UTC lunar time badges cleanly", () => {
    expect(formatMoonLabel(15.2, "Waxing Crescent")).toBe("15.2% (Waxing Crescent)");
    expect(formatLunarTimeUtc("2026-12-25T17:40:00Z")).toBe("17:40 UTC");
    expect(formatLunarTimeUtc(null)).toBe("—");
  });

  it("computes local offline UTC moonrise/moonset for UK lake coordinates via suncalc", () => {
    const result = calculateMoonriseMoonset("2026-12-25T14:00:00Z", 52.04, -0.76);
    expect(result.moonrise_at).toMatch(/^2026-12-25T17:\d{2}:\d{2}Z$/);
    expect(result.moonset_at).toMatch(/^2026-12-25T09:\d{2}:\d{2}Z$/);
  });

  it("validates latitude and longitude bounds strictly", () => {
    expect(() => calculateMoonriseMoonset("2026-12-25T14:00:00Z", 95, 0)).toThrow(
      RangeError,
    );
    expect(() => calculateMoonriseMoonset("2026-12-25T14:00:00Z", 52, 185)).toThrow(
      RangeError,
    );
  });
});
