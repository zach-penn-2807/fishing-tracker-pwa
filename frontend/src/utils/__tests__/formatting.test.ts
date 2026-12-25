import { describe, expect, it } from "vitest";
import {
  formatCarpRatio,
  formatDuration,
  formatTimeWindow,
  formatWeight,
  gramsToKg,
  gramsToLbOz,
  kgToGrams,
  lbOzToGrams,
  normalizeWeightUnit,
} from "../formatting";

describe("formatting.ts — 1:1 parity with src/utils/formatting.py", () => {
  it("normalizes weight units safely to lb or kg", () => {
    expect(normalizeWeightUnit("kg")).toBe("kg");
    expect(normalizeWeightUnit(" KG ")).toBe("kg");
    expect(normalizeWeightUnit("lb")).toBe("lb");
    expect(normalizeWeightUnit("stone")).toBe("lb");
    expect(normalizeWeightUnit(null)).toBe("lb");
    expect(normalizeWeightUnit(undefined)).toBe("lb");
  });

  it("matches Python lb_oz_to_grams and kg_to_grams golden vectors", () => {
    expect(lbOzToGrams(46, 4)).toBe(20979);
    expect(lbOzToGrams(12, 12)).toBe(5783);
    expect(lbOzToGrams(0, 15.9)).toBe(451);
    expect(kgToGrams(14.37)).toBe(14370);
  });

  it("matches Python grams_to_lb_oz (including 16 oz carry) and grams_to_kg", () => {
    expect(gramsToLbOz(0)).toEqual([0, 0]);
    expect(gramsToLbOz(450)).toEqual([1, 0]);
    expect(gramsToLbOz(453)).toEqual([1, 0]);
    expect(gramsToLbOz(454)).toEqual([1, 0]);
    expect(gramsToLbOz(5443)).toEqual([12, 0]);
    expect(gramsToLbOz(14175)).toEqual([31, 4]);
    expect(gramsToLbOz(20979)).toEqual([46, 4]);

    expect(gramsToKg(0)).toBe(0);
    expect(gramsToKg(450)).toBe(0.45);
    expect(gramsToKg(5443)).toBe(5.44);
    expect(gramsToKg(14175)).toBe(14.18);
    expect(gramsToKg(20979)).toBe(20.98);
  });

  it("matches Python format_weight in lb and kg modes with/without secondary", () => {
    expect(formatWeight(20979, "lb")).toBe("46 lb 4 oz (20.98 kg)");
    expect(formatWeight(20979, "kg")).toBe("20.98 kg (46 lb 4 oz)");
    expect(formatWeight(20979, "lb", false)).toBe("46 lb 4 oz");
    expect(formatWeight(20979, "kg", false)).toBe("20.98 kg");
    expect(formatWeight(0, "lb")).toBe("0 lb 0 oz (0.00 kg)");
    expect(formatWeight(14175, "kg")).toBe("14.18 kg (31 lb 4 oz)");
  });

  it("formats elapsed durations and swim time windows identically to Python", () => {
    expect(formatDuration("2026-05-20T06:00", "2026-05-21T01:12")).toBe("19h 12m");
    expect(formatDuration("2026-05-20T08:00", "2026-05-20T07:00")).toBe("0h 0m");
    expect(formatTimeWindow("2026-05-20T06:00", "2026-05-20T13:30")).toBe(
      "06:00 – 13:30",
    );
    expect(formatTimeWindow("2026-05-20T06:00", null)).toBe("06:00 – Ongoing");
  });

  it("formats simplified Mirror vs. Common carp ratios identically to Python", () => {
    expect(formatCarpRatio(0, 0)).toBe("0% Mirror / 0% Common (0M / 0C)");
    expect(formatCarpRatio(6, 4)).toBe("60% Mirror / 40% Common (3:2 • 6M / 4C)");
    expect(formatCarpRatio(3, 0)).toBe("100% Mirror / 0% Common (3:0 • 3M / 0C)");
  });
});
