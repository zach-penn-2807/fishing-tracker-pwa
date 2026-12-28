import { describe, expect, it } from "vitest";
import { kgToGrams, lbOzToGrams } from "../../../utils/formatting";
import {
  buildActiveFilterBadges,
  buildCatchesQueryParams,
  countActiveFilters,
  createEmptyFilterState,
  parseAskFilterPills,
  toggleStringSelection,
} from "../filterUtils";

describe("filterUtils", () => {
  it("parses all Ask Your Logbook pill formats into canonical integer gram CompoundFilterState", () => {
    const parsed = parseAskFilterPills([
      "Lake: Dovecote",
      "Lake: dovecote",
      "Swim: Motorway Swim",
      "Variety: mirror",
      "Rod: left",
      "Bait: Krill Wafter",
      "Rig: Ronnie Rig",
      "Season: autumn",
      "Moon: full moon",
      "Pressure: falling",
      "Wind: sw",
      "Weight: ≥ 30 lb",
      "Weight: ≤ 20 kg",
      "Dates: 2026-04-01 to 2026-04-30",
      "Unknown: ignore-me",
      "Malformed pill without colon",
    ]);

    expect(parsed).toEqual({
      lakes: ["Dovecote"],
      swims: ["Motorway Swim"],
      carpTypes: ["Mirror"],
      rods: ["Left"],
      baits: ["Krill Wafter"],
      rigs: ["Ronnie Rig"],
      seasons: ["Autumn"],
      moonPhases: ["Full Moon"],
      pressureTrends: ["Falling"],
      windDirections: ["SW"],
      minGrams: lbOzToGrams(30, 0),
      maxGrams: kgToGrams(20),
      dateFrom: "2026-04-01",
      dateTo: "2026-04-30",
      hasPhotoOnly: false,
    });
    expect(countActiveFilters(parsed)).toBe(14);
  });

  it("supports ASCII >= / <= weight operators, kg min thresholds, and From/To date pills", () => {
    const parsed = parseAskFilterPills([
      "Weight: >= 13.6 kg",
      "Weight: <= 40 lb",
      "From: 2026-01-10",
      "To: 2026-12-28",
      "Weight: >= nope",
      "From: bad-date",
    ]);

    expect(parsed.minGrams).toBe(kgToGrams(13.6));
    expect(parsed.maxGrams).toBe(lbOzToGrams(40, 0));
    expect(parsed.dateFrom).toBe("2026-01-10");
    expect(parsed.dateTo).toBe("2026-12-28");
  });

  it("builds removable active filter badges in active unit and omits empty query params", () => {
    const state = {
      ...createEmptyFilterState(),
      lakes: ["Dovecote", "Pit 2"],
      carpTypes: ["Mirror"] as ["Mirror"],
      minGrams: lbOzToGrams(30, 0),
      hasPhotoOnly: true,
    };

    const badgesLb = buildActiveFilterBadges(state, "lb");
    expect(badgesLb.map((b) => b.label)).toEqual([
      "Lake: Dovecote",
      "Lake: Pit 2",
      "Variety: Mirror",
      "Min: 30 lb 0 oz",
      "Photos Only",
    ]);

    const badgesKg = buildActiveFilterBadges(state, "kg");
    expect(badgesKg.find((b) => b.id === "minGrams")?.label).toBe("Min: 13.61 kg");

    const withoutDovecote = badgesLb[0]!.remove(state);
    expect(withoutDovecote.lakes).toEqual(["Pit 2"]);

    const withoutMin = badgesLb.find((b) => b.id === "minGrams")!.remove(state);
    expect(withoutMin.minGrams).toBeNull();

    const query = buildCatchesQueryParams(state, {
      sortBy: "weight_desc",
      limit: 20,
      offset: 40,
    });
    expect(query).toEqual({
      lake_name: ["Dovecote", "Pit 2"],
      carp_type: ["Mirror"],
      min_grams: 13608,
      inclusive_weight: true,
      has_photo: true,
      sort_by: "weight_desc",
      limit: 20,
      offset: 40,
    });
    expect("swim_name" in query).toBe(false);
    expect("max_grams" in query).toBe(false);

    expect(toggleStringSelection(["a", "b"], "b")).toEqual(["a"]);
    expect(toggleStringSelection(["a"], "b")).toEqual(["a", "b"]);
  });
});
