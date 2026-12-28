import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import type { AnalyticsSnapshotDTO, BootstrapResponse, CatchDTO } from "../../api/client";
import { saveCachedAnalyticsSnapshot } from "../../offline/queueStore";

function makeBootstrap(overrides: Partial<BootstrapResponse> = {}): BootstrapResponse {
  return {
    public_demo_enabled: false,
    require_owner_auth: false,
    is_locked: false,
    is_demo_mode: false,
    is_test_mode: false,
    owner_unlock_configured: true,
    environment_label: "Live",
    status: {
      storage: "Local SQLite (Live)",
      media: "Local Disk Media",
      nlq: "AI Explore Ready",
    },
    active_session: null,
    tackle: {
      lakes: ["Dovecote", "Pit 2"],
      swims_by_lake: { Dovecote: ["Motorway Swim"], "Pit 2": ["Point"] },
      baits: ["Krill Wafter"],
      rigs: ["Ronnie Rig"],
    },
    demo_nlq_remaining: null,
    ...overrides,
  };
}

function makeSnapshot(overrides: Partial<AnalyticsSnapshotDTO> = {}): AnalyticsSnapshotDTO {
  return {
    lake_scope: null,
    summary: {
      total_catches: 6,
      mirror_count: 4,
      common_count: 2,
      personal_best_grams: 17463,
      average_weight_grams: 12000,
      total_sessions: 4,
      closed_sessions: 3,
      open_sessions_excluded: 1,
      blank_sessions: 1,
      blank_rate_pct: 33.3,
      total_hours_fished: 72.5,
      closed_session_catches: 5,
      hours_per_fish: 14.5,
    },
    pb_progression: [
      {
        caught_at: "2026-04-01T08:00",
        weight_grams: 13608,
        carp_type: "Mirror",
        lake_name: "Pit 2",
        swim_name: "Point",
      },
      {
        caught_at: "2026-05-12T04:15",
        weight_grams: 17463,
        carp_type: "Common",
        lake_name: "Dovecote",
        swim_name: "Motorway Swim",
      },
    ],
    hourly_bites_uk: Array.from({ length: 24 }, (_, hour) => ({
      hour,
      catches: hour === 4 ? 3 : 0,
    })),
    weight_grams_list: [8000, 10000, 11000, 12000, 13608, 17463],
    swim_efficiency: [
      {
        label: "Motorway Swim",
        catches: 4,
        mirrors: 3,
        commons: 1,
        max_grams: 17463,
        avg_grams: 12500,
        hours_fished: 48,
        hours_per_fish: 12.0,
      },
    ],
    rod_breakdown: [
      {
        label: "Left",
        catches: 3,
        mirrors: 2,
        commons: 1,
        max_grams: 17463,
        avg_grams: 13000,
      },
    ],
    bait_leaderboard: [
      {
        label: "Krill Wafter",
        catches: 4,
        mirrors: 3,
        commons: 1,
        max_grams: 17463,
        avg_grams: 12500,
      },
    ],
    rig_leaderboard: [
      {
        label: "Ronnie Rig",
        catches: 4,
        mirrors: 3,
        commons: 1,
        max_grams: 17463,
        avg_grams: 12500,
      },
    ],
    bait_rig_matrix: [
      {
        bait: "Krill Wafter",
        rig: "Ronnie Rig",
        catches: 4,
        max_grams: 17463,
        avg_grams: 12500,
      },
    ],
    pressure_trend_breakdown: [
      {
        label: "Falling",
        catches: 4,
        mirrors: 3,
        commons: 1,
        max_grams: 17463,
        avg_grams: 12500,
      },
    ],
    wind_direction_breakdown: [
      {
        label: "SW",
        catches: 3,
        mirrors: 2,
        commons: 1,
        max_grams: 17463,
        avg_grams: 12500,
      },
    ],
    moon_phase_breakdown: [
      {
        label: "Full Moon",
        catches: 3,
        mirrors: 2,
        commons: 1,
        max_grams: 17463,
        avg_grams: 12500,
      },
    ],
    ...overrides,
  };
}

function makeCatch(id: number, overrides: Partial<CatchDTO> = {}): CatchDTO {
  return {
    id,
    session_id: 1,
    swim_stint_id: 1,
    lake_name: "Dovecote",
    swim_name: "Motorway Swim",
    caught_at: `2026-05-12T0${id % 9}:15`,
    carp_type: id % 2 === 0 ? "Mirror" : "Common",
    weight_grams: id === 1 ? 17463 : 10000 + id * 300,
    rod: "Middle",
    bait: "Krill Wafter",
    rig: "Ronnie Rig",
    description: "",
    notes: "",
    moon_illumination_pct: 92.4,
    moon_phase: "Full Moon",
    photo_key: id === 1 ? "photo-pb.webp" : null,
    ...overrides,
  };
}

const PRESETS = [
  { id: "best_moon_phases", label: "Best moon phases", aggregation_intent: "leaderboard_moon", recommended_chart: "moon_phase" },
  { id: "top_swims", label: "Top swims by catch rate", aggregation_intent: "leaderboard_swim", recommended_chart: "swim_efficiency" },
  { id: "biggest_5_mirrors", label: "Biggest 5 mirrors", aggregation_intent: "top_catches", recommended_chart: "weight_distribution" },
  { id: "best_bite_hours", label: "Best bite hours (UK time)", aggregation_intent: "hourly_bites", recommended_chart: "hourly_bites" },
  { id: "winning_bait_rig", label: "Winning Bait × Rig combos", aggregation_intent: "bait_rig_matrix", recommended_chart: "bait_rig_heatmap" },
];

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Tab 3: ExploreTab (Ask & Stats)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, "", "/explore");
    Object.defineProperty(window.navigator, "onLine", {
      value: true,
      configurable: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads 5 dynamic presets, runs preset without using Demo quota, auto-refreshes units, and caps matched catches at 5 with PhotoLightbox", async () => {
    const user = userEvent.setup();
    const seenPresetUnits: string[] = [];

    const sevenCatches = Array.from({ length: 7 }, (_, i) => makeCatch(i + 1));

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const req = input instanceof Request ? input : null;
      const url = typeof input === "string" ? input : req ? req.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            public_demo_enabled: true,
            is_demo_mode: true,
            environment_label: "Demo",
            demo_nlq_remaining: 3,
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse(makeSnapshot());
      }
      if (url.includes("/api/nlq/presets/best_moon_phases")) {
        const body = req ? ((await req.clone().json()) as { primary_unit?: string }) : {};
        const unit = body.primary_unit ?? "lb";
        seenPresetUnits.push(unit);
        return jsonResponse({
          question: "Best moon phases",
          source: "preset",
          is_supported: true,
          answer:
            unit === "kg"
              ? "Top fish is **17.46 kg** on *Full Moon*."
              : "Top fish is **38 lb 8 oz** on *Full Moon*.",
          filter_pills: ["Moon: Full Moon"],
          chart_kind: "moon_phase",
          chart_data: {
            items: [
              {
                label: "Full Moon",
                catches: 3,
                mirrors: 2,
                commons: 1,
                max_grams: 17463,
                avg_grams: 12500,
              },
            ],
          },
          matched_catches: sevenCatches,
          total_matched: 7,
          effort_safe: false,
          from_cache: false,
          demo_remaining: 3,
        });
      }
      if (url.includes("/api/nlq/presets")) {
        return jsonResponse({
          presets: PRESETS,
          demo_nlq_remaining: 3,
          demo_nlq_max_questions: 3,
        });
      }
      if (url.includes("/api/catches")) {
        return jsonResponse({
          items: [makeCatch(1)],
          total: 1,
          limit: 20,
          offset: 0,
          has_more: false,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    expect(await screen.findByTestId("explore-tab")).toBeInTheDocument();
    expect(await screen.findByTestId("demo-quota-badge")).toHaveTextContent("3/3 Demo queries left");

    // All 5 dynamic presets are rendered
    for (const preset of PRESETS) {
      expect(screen.getByRole("button", { name: preset.label })).toBeInTheDocument();
    }

    // Running a preset does NOT decrement Demo quota
    await user.click(screen.getByRole("button", { name: "Best moon phases" }));
    expect(await screen.findByTestId("nlq-answer-card")).toHaveTextContent("38 lb 8 oz");
    expect(screen.getByTestId("demo-quota-badge")).toHaveTextContent("3/3 Demo queries left");
    expect(screen.getByTestId("chart-moon-phase")).toBeInTheDocument();

    // Matched catches capped at 5 initially with expand toggle
    expect(screen.getAllByTestId("nlq-catch-row")).toHaveLength(5);
    await user.click(screen.getByRole("button", { name: "Show all 7 catches" }));
    expect(screen.getAllByTestId("nlq-catch-row")).toHaveLength(7);

    // Tapping photo thumbnail opens shared PhotoLightbox
    await user.click(screen.getByRole("button", { name: "View photo of Common catch" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close photo lightbox" }));

    // Flipping top-bar lb/oz -> kg auto-refreshes open preset answer with zero quota cost
    await user.click(screen.getByRole("button", { name: "kg" }));
    await waitFor(() => {
      expect(seenPresetUnits).toEqual(["lb", "kg"]);
      expect(screen.getByTestId("nlq-answer-card")).toHaveTextContent("17.46 kg");
    });

    // Refine in Filter jumps to live FilterPanel auto-hydrated with carried filter pills
    await user.click(screen.getByRole("button", { name: "Refine in Filter" }));
    expect(await screen.findByTestId("filter-panel")).toBeInTheDocument();
    expect(await screen.findByTestId("active-filter-chips")).toHaveTextContent("Moon: Full Moon");
  });

  it("handles live AI query, XSS-safe Markdown, Demo 429 limit state, and live Phase 18 panels", async () => {
    const user = userEvent.setup();
    let askCount = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            public_demo_enabled: true,
            is_demo_mode: true,
            environment_label: "Demo",
            demo_nlq_remaining: 1,
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse(makeSnapshot());
      }
      if (url.includes("/api/nlq/presets")) {
        return jsonResponse({
          presets: PRESETS,
          demo_nlq_remaining: 1,
          demo_nlq_max_questions: 3,
        });
      }
      if (url.includes("/api/analytics/compare")) {
        return jsonResponse({
          mode: "lake",
          lake_scope: null,
          side_a: {
            label: "Lake A: Dovecote",
            value: "Dovecote",
            total: 4,
            mirrors: 3,
            commons: 1,
            max_grams: 17463,
            avg_grams: 12000,
            rods: {},
            effort_safe: true,
            closed_sessions: 2,
            blank_rate_pct: 0,
            hours_fished: 36,
            hours_per_fish: 9,
          },
          side_b: {
            label: "Lake B: Pit 2",
            value: "Pit 2",
            total: 2,
            mirrors: 1,
            commons: 1,
            max_grams: 13000,
            avg_grams: 11000,
            rods: {},
            effort_safe: true,
            closed_sessions: 1,
            blank_rate_pct: 0,
            hours_fished: 24,
            hours_per_fish: 12,
          },
        });
      }
      if (url.includes("/api/catches")) {
        return jsonResponse({
          items: [makeCatch(1)],
          total: 1,
          limit: 12,
          offset: 0,
          has_more: false,
        });
      }
      if (url.includes("/api/nlq/ask")) {
        askCount += 1;
        if (askCount === 1) {
          return jsonResponse({
            question: "Biggest mirror",
            source: "ai",
            is_supported: true,
            answer: "Found **1** catch <script>window.pwn=1</script> on *Dovecote*.",
            filter_pills: ["Variety: Mirror"],
            matched_catches: [makeCatch(1)],
            total_matched: 1,
            effort_safe: false,
            from_cache: false,
            demo_remaining: 0,
          });
        }
        return jsonResponse(
          {
            question: "Another",
            source: "ai",
            is_supported: false,
            answer: "Demo limit reached.",
            filter_pills: [],
            matched_catches: [],
            total_matched: 0,
            effort_safe: false,
            from_cache: false,
            demo_remaining: 0,
            error: "Demo limit reached.",
            error_code: "demo_limit_reached",
          },
          429,
        );
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const { container } = render(<App />);

    const input = await screen.findByLabelText("Ask your logbook");
    await user.type(input, "Biggest mirror");
    await user.click(screen.getByRole("button", { name: "Run logbook query" }));

    expect(await screen.findByTestId("demo-limit-card")).toBeInTheDocument();
    expect(screen.getByTestId("demo-quota-badge")).toHaveTextContent("0/3 Demo queries left");
    expect(screen.getByLabelText("Ask your logbook")).toBeDisabled();
    expect(container.querySelector("script")).toBeNull();
    // Presets remain clickable even when 0/3 Demo queries left
    expect(screen.getByRole("button", { name: "Top swims by catch rate" })).not.toBeDisabled();

    // Verify live Compare & Gallery Phase 18 panels
    await user.click(screen.getByRole("tab", { name: "Compare" }));
    expect(await screen.findByTestId("compare-panel")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Gallery" }));
    expect(await screen.findByTestId("gallery-panel")).toBeInTheDocument();
  });

  it("supports Stats lake scoping, Option B open-session notice, 3 segmented chart tabs, and offline cache fallback", async () => {
    const user = userEvent.setup();
    const seenUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      seenUrls.push(url);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      if (url.includes("/api/nlq/presets")) {
        return jsonResponse({
          presets: PRESETS,
          demo_nlq_remaining: null,
          demo_nlq_max_questions: 3,
        });
      }
      if (url.includes("/api/analytics/snapshot")) {
        const isDovecote = url.includes("lake_name=Dovecote");
        return jsonResponse(
          makeSnapshot({
            lake_scope: isDovecote ? "Dovecote" : null,
            summary: {
              ...makeSnapshot().summary,
              total_catches: isDovecote ? 4 : 6,
            },
          }),
        );
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    await user.click(await screen.findByRole("tab", { name: "Stats" }));
    expect(await screen.findByTestId("stats-panel")).toBeInTheDocument();
    expect(screen.getByTestId("open-sessions-notice")).toHaveTextContent(
      "1 active session is excluded",
    );

    // Lake scope chip queries /api/analytics/snapshot?lake_name=Dovecote
    await user.click(screen.getByRole("button", { name: "Dovecote" }));
    await waitFor(() => {
      expect(seenUrls.some((u) => u.includes("lake_name=Dovecote"))).toBe(true);
      expect(screen.getByText("4 Catches")).toBeInTheDocument();
    });

    // Switch through all 3 segmented chart categories
    await user.click(screen.getByRole("tab", { name: "Swims & Tackle" }));
    expect(await screen.findByTestId("chart-swim-efficiency")).toBeInTheDocument();
    expect(screen.getByTestId("chart-bait-rig-heatmap")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Conditions & Moon" }));
    expect(await screen.findByTestId("chart-pressure-trend")).toBeInTheDocument();
    expect(screen.getByTestId("chart-moon-phase")).toBeInTheDocument();

    // Going offline pauses Ask and jumps cleanly into cached Stats
    saveCachedAnalyticsSnapshot({
      lakeScope: null,
      savedAt: "2026-12-28T13:00:00Z",
      snapshot: makeSnapshot(),
    });
    await act(async () => {
      Object.defineProperty(window.navigator, "onLine", {
        value: false,
        configurable: true,
      });
      window.dispatchEvent(new Event("offline"));
    });

    await user.click(screen.getByRole("tab", { name: "Ask" }));
    expect(await screen.findByTestId("ask-offline-state")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View Stats Offline" }));
    expect(await screen.findByTestId("stats-offline-banner")).toHaveTextContent(
      "Offline — showing cached stats (All Lakes)",
    );
  });
});
