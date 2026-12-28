import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BootstrapResponse, CatchDTO, PaginatedCatchesDTO } from "../../../api/client";
import { AppProvider } from "../../../context/AppContext";
import { FilterPanel } from "../FilterPanel";

function makeBootstrap(): BootstrapResponse {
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
      swims_by_lake: {
        Dovecote: ["Motorway Swim"],
        "Pit 2": ["Point"],
      },
      baits: ["Krill Wafter", "Sweetcorn"],
      rigs: ["Ronnie Rig"],
    },
    demo_nlq_remaining: null,
  };
}

function makeCatch(id: number, overrides: Partial<CatchDTO> = {}): CatchDTO {
  return {
    id,
    session_id: 7,
    swim_stint_id: 10,
    lake_name: "Dovecote",
    swim_name: "Motorway Swim",
    caught_at: `2026-05-12T0${id % 9}:15`,
    carp_type: "Mirror",
    weight_grams: 14000 + id * 100,
    rod: "Middle",
    bait: "Krill Wafter",
    rig: "Ronnie Rig",
    description: "",
    notes: "",
    moon_illumination_pct: 88.0,
    moon_phase: "Full Moon",
    photo_key: id === 1 ? "catch-1.webp" : null,
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("FilterPanel & CompoundFilterSheet", () => {
  beforeEach(() => {
    window.localStorage.clear();
    Object.defineProperty(window.navigator, "onLine", {
      value: true,
      configurable: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("applies multi-select chips as repeated query params, converts 30 lb+ to grams, validates min > max, and removes individual badges", async () => {
    const user = userEvent.setup();
    const seenUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/catches")) {
        seenUrls.push(url);
        const payload: PaginatedCatchesDTO = {
          items: [makeCatch(1)],
          total: 25,
          limit: 20,
          offset: 0,
          has_more: true,
        };
        return jsonResponse(payload);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <FilterPanel
          allTimePbGrams={14100}
          carriedFilterPills={[]}
          onConsumeCarriedPills={() => {}}
          onOpenPhoto={() => {}}
          onSwitchToStats={() => {}}
        />
      </AppProvider>,
    );

    expect(await screen.findByTestId("filter-catch-card")).toBeInTheDocument();

    // Open compound filter sheet
    await user.click(screen.getByRole("button", { name: /Open Filters/i }));
    expect(await screen.findByTestId("compound-filter-sheet")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Dovecote" }));
    await user.click(screen.getByRole("button", { name: "Pit 2" }));
    await user.click(screen.getByRole("button", { name: "Mirror" }));
    await user.click(screen.getByRole("button", { name: "30 lb+" }));

    // Test inline validation: max < min blocks apply
    await user.type(screen.getByLabelText("Max (lb)"), "10");
    await user.click(screen.getByRole("button", { name: "Apply Filters" }));
    expect(await screen.findByTestId("filter-validation-error")).toHaveTextContent(
      "Minimum weight cannot be greater than maximum weight.",
    );

    // Clear max and apply
    await user.clear(screen.getByLabelText("Max (lb)"));
    await user.click(screen.getByRole("button", { name: "Apply Filters" }));

    await waitFor(() => {
      const matchedUrl = seenUrls.find((u) => u.includes("min_grams=13608"));
      expect(matchedUrl).toBeDefined();
      const params = new URL(matchedUrl!, "http://localhost").searchParams;
      expect(params.getAll("lake_name")).toEqual(["Dovecote", "Pit 2"]);
      expect(params.getAll("carp_type")).toEqual(["Mirror"]);
      expect(params.get("min_grams")).toBe("13608");
    });

    // Remove single badge
    await user.click(screen.getByRole("button", { name: "Remove filter Lake: Pit 2" }));
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Remove filter Lake: Pit 2" })).not.toBeInTheDocument();
    });

    // Sort & pagination
    await user.selectOptions(screen.getByLabelText("Sort filtered catches"), "weight_desc");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => {
      expect(
        seenUrls.some((u) => {
          const p = new URL(u, "http://localhost").searchParams;
          return p.get("sort_by") === "weight_desc" && p.get("offset") === "20";
        }),
      ).toBe(true);
    });
  });

  it("auto-hydrates carried Ask filter pills, supports PhotoLightbox, and triggers lazy StintMismatchSheet on Edit save", async () => {
    const user = userEvent.setup();
    const onConsume = vi.fn();
    const onOpenPhoto = vi.fn();
    const onSwitchToStats = vi.fn();
    let fetchedSessionForMismatch = false;
    const seenCatchUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const req = input instanceof Request ? input : null;
      const url = typeof input === "string" ? input : req ? req.url : String(input);
      const method = req?.method ?? "GET";

      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/catches/1") && method === "PATCH") {
        return jsonResponse({
          catch: makeCatch(1, { caught_at: "2026-05-12T18:00" }),
          stint_mismatch: {
            id: 11,
            session_id: 7,
            swim_name: "The Point",
            started_at: "2026-05-12T12:00",
            ended_at: null,
          },
          notices: [],
          deleted_photos: 0,
        });
      }
      if (url.includes("/api/sessions/7")) {
        fetchedSessionForMismatch = true;
        return jsonResponse({
          session: {
            id: 7,
            lake_name: "Dovecote",
            start_time: "2026-05-12T00:00",
            end_time: null,
            notes: "",
            stint_count: 2,
            catch_count: 1,
            photo_count: 1,
            biggest_grams: 14100,
          },
          stints: [
            { id: 10, session_id: 7, swim_name: "Motorway Swim", started_at: "2026-05-12T00:00", ended_at: "2026-05-12T12:00" },
            { id: 11, session_id: 7, swim_name: "The Point", started_at: "2026-05-12T12:00", ended_at: null },
          ],
          catches: [makeCatch(1)],
        });
      }
      if (url.includes("/api/catches")) {
        seenCatchUrls.push(url);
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

    const { rerender } = render(
      <AppProvider>
        <FilterPanel
          allTimePbGrams={14100}
          carriedFilterPills={["Moon: Full Moon", "Weight: ≥ 30 lb"]}
          onConsumeCarriedPills={onConsume}
          onOpenPhoto={onOpenPhoto}
          onSwitchToStats={onSwitchToStats}
        />
      </AppProvider>,
    );

    await waitFor(() => {
      expect(onConsume).toHaveBeenCalledTimes(1);
      expect(
        seenCatchUrls.some((u) => {
          const p = new URL(u, "http://localhost").searchParams;
          return p.get("moon_phase") === "Full Moon" && p.get("min_grams") === "13608";
        }),
      ).toBe(true);
    });

    expect(await screen.findByTestId("active-filter-chips")).toHaveTextContent("Moon: Full Moon");

    // Tap photo thumbnail -> opens shared PhotoLightbox
    await user.click(screen.getByRole("button", { name: "View photo of Mirror catch" }));
    expect(onOpenPhoto).toHaveBeenCalledTimes(1);

    // Inline Edit -> save timestamp change -> lazily fetches /api/sessions/7 -> StintMismatchSheet
    await user.click(screen.getByRole("button", { name: "Edit Mirror catch" }));
    expect(await screen.findByTestId("edit-catch-sheet")).toBeInTheDocument();
    const timeInput = screen.getByLabelText("24h Time");
    await user.clear(timeInput);
    await user.type(timeInput, "18:00");
    await user.click(screen.getByRole("button", { name: "SAVE CATCH" }));

    expect(await screen.findByTestId("stint-mismatch-sheet")).toBeInTheDocument();
    expect(fetchedSessionForMismatch).toBe(true);

    // Offline fallback
    await act(async () => {
      Object.defineProperty(window.navigator, "onLine", {
        value: false,
        configurable: true,
      });
      window.dispatchEvent(new Event("offline"));
    });
    rerender(
      <AppProvider>
        <FilterPanel
          allTimePbGrams={14100}
          carriedFilterPills={[]}
          onConsumeCarriedPills={onConsume}
          onOpenPhoto={onOpenPhoto}
          onSwitchToStats={onSwitchToStats}
        />
      </AppProvider>,
    );
    expect(await screen.findByTestId("filter-offline-state")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View Stats Offline" }));
    expect(onSwitchToStats).toHaveBeenCalledTimes(1);
  });
});
