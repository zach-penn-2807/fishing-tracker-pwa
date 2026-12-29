import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BootstrapResponse, CatchDTO } from "../../../api/client";
import { AppProvider } from "../../../context/AppContext";
import { PhotoGalleryPanel } from "../PhotoGalleryPanel";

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
      swims_by_lake: {},
      baits: [],
      rigs: [],
    },
    demo_nlq_remaining: null,
    ...overrides,
  };
}

function makePhotoCatch(id: number, overrides: Partial<CatchDTO> = {}): CatchDTO {
  return {
    id,
    session_id: 1,
    swim_stint_id: 1,
    lake_name: id === 1 ? "Dovecote" : "Pit 2",
    swim_name: "Point",
    caught_at: "2026-05-12T06:15",
    carp_type: id === 1 ? "Mirror" : "Common",
    weight_grams: 17463 - id * 500,
    rod: "Middle",
    bait: "Krill Wafter",
    rig: "Ronnie Rig",
    description: "",
    notes: "",
    moon_illumination_pct: 90,
    moon_phase: "Full Moon",
    photo_key: `photo-${id}.webp`,
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("PhotoGalleryPanel", () => {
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

  it("queries heaviest-first photos (limit=12), gates gold PB strictly to all-time PB, filters by species/lake, paginates rank #13, and opens Lightbox", async () => {
    const user = userEvent.setup();
    const seenUrls: string[] = [];
    const onOpenPhoto = vi.fn();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/catches")) {
        seenUrls.push(url);
        const p = new URL(url, "http://localhost").searchParams;
        const offset = Number.parseInt(p.get("offset") ?? "0", 10);
        const carpFilter = p.getAll("carp_type");
        if (carpFilter.includes("Common")) {
          // Common #1 is lighter than all-time PB (16963g) -> must NOT get gold PB badge
          return jsonResponse({
            items: [makePhotoCatch(2, { weight_grams: 12000, carp_type: "Common" })],
            total: 1,
            limit: 12,
            offset: 0,
            has_more: false,
          });
        }
        return jsonResponse({
          items: [makePhotoCatch(offset === 0 ? 1 : 13)],
          total: 13,
          limit: 12,
          offset,
          has_more: offset === 0,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <PhotoGalleryPanel
          allTimePbGrams={16963}
          onOpenPhoto={onOpenPhoto}
          onSwitchToStats={() => {}}
        />
      </AppProvider>,
    );

    expect(await screen.findByTestId("pb-gallery-grid")).toBeInTheDocument();
    expect(screen.getByTestId("gallery-pb-badge")).toHaveTextContent("#1 PB");
    expect(
      seenUrls.some((u) => {
        const p = new URL(u, "http://localhost").searchParams;
        return (
          p.get("has_photo") === "true" &&
          p.get("sort_by") === "weight_desc" &&
          p.get("limit") === "12"
        );
      }),
    ).toBe(true);

    // Click card -> opens shared PhotoLightbox at index 0
    await user.click(screen.getByTestId("pb-photo-card"));
    expect(onOpenPhoto).toHaveBeenCalledTimes(1);

    // Next page -> cross-page rank #13
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByTestId("gallery-rank-badge")).toHaveTextContent("#13");

    // Species filter Common -> #1 Common must NOT falsely display gold PB badge
    await user.click(screen.getByRole("button", { name: "Common" }));
    expect(await screen.findByTestId("gallery-rank-badge")).toHaveTextContent("#1");
    expect(screen.queryByTestId("gallery-pb-badge")).not.toBeInTheDocument();

    // Lake filter chip
    await user.click(screen.getByRole("button", { name: "Pit 2" }));
    await waitFor(() => {
      expect(
        seenUrls.some((u) => new URL(u, "http://localhost").searchParams.get("lake_name") === "Pit 2"),
      ).toBe(true);
    });
  });

  it("shows empty state with Attach Photos in Sessions CTA and amber offline fallback", async () => {
    const user = userEvent.setup();
    const onSwitchToStats = vi.fn();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/catches")) {
        return jsonResponse({ items: [], total: 0, limit: 12, offset: 0, has_more: false });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const { rerender } = render(
      <AppProvider>
        <PhotoGalleryPanel
          allTimePbGrams={null}
          onOpenPhoto={() => {}}
          onSwitchToStats={onSwitchToStats}
        />
      </AppProvider>,
    );

    expect(await screen.findByTestId("gallery-empty-state")).toHaveTextContent(
      "No Catch Photos Yet",
    );
    expect(screen.getByTestId("gallery-empty-state")).toHaveTextContent(
      "Attach bankside photos to your catches in Sessions to build your PB trophy wall.",
    );
    expect(screen.getByRole("button", { name: "Attach Photos in Sessions" })).toBeInTheDocument();

    await act(async () => {
      Object.defineProperty(window.navigator, "onLine", {
        value: false,
        configurable: true,
      });
      window.dispatchEvent(new Event("offline"));
    });
    rerender(
      <AppProvider>
        <PhotoGalleryPanel
          allTimePbGrams={null}
          onOpenPhoto={() => {}}
          onSwitchToStats={onSwitchToStats}
        />
      </AppProvider>,
    );

    expect(await screen.findByTestId("gallery-offline-state")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View Stats Offline" }));
    expect(onSwitchToStats).toHaveBeenCalledTimes(1);
  });

  it("explains optional 5-photo test uploads in Demo Mode when gallery is empty", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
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
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/catches")) {
        return jsonResponse({ items: [], total: 0, limit: 12, offset: 0, has_more: false });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <PhotoGalleryPanel
          allTimePbGrams={null}
          onOpenPhoto={() => {}}
          onSwitchToStats={() => {}}
        />
      </AppProvider>,
    );

    const emptyCard = await screen.findByTestId("gallery-empty-state");
    expect(emptyCard).toHaveTextContent("No Catch Photos Yet");
    expect(emptyCard).toHaveTextContent("Demo sessions start without stock photos.");
    expect(emptyCard).toHaveTextContent("up to 5 test photos");
    expect(emptyCard).toHaveTextContent("EXIF/GPS-stripped WebP uploads");
    expect(screen.getByRole("button", { name: "Attach Photos in Sessions" })).toBeInTheDocument();
  });
});
