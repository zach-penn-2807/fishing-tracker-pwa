import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionDetailDTO, SessionSummaryDTO } from "../../api/client";
import { AppProvider } from "../../context/AppContext";
import { saveCachedSessions, saveOfflineQueue, createCatchEvent } from "../../offline/queueStore";
import { SessionsTab } from "../SessionsTab";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeBootstrap() {
  return {
    public_demo_enabled: false,
    require_owner_auth: false,
    is_locked: false,
    is_demo_mode: false,
    is_test_mode: false,
    owner_unlock_configured: true,
    environment_label: "Live",
    status: { storage: "Local", media: "Local", nlq: "Ready" },
    active_session: null,
    tackle: {
      lakes: ["Dovecote", "Pit 2"],
      swims_by_lake: { Dovecote: ["Motorway Swim", "Point"], "Pit 2": ["Car Park"] },
      baits: ["Cell Boilie", "Krill Wafter"],
      rigs: ["Ronnie Rig"],
    },
    demo_nlq_remaining: null,
  };
}

function makeSessionSummary(id: number, overrides: Partial<SessionSummaryDTO> = {}): SessionSummaryDTO {
  return {
    id,
    lake_name: id % 2 === 0 ? "Pit 2" : "Dovecote",
    start_time: `2026-12-${String(Math.max(1, 20 - id)).padStart(2, "0")}T08:00`,
    end_time: `2026-12-${String(Math.max(1, 20 - id)).padStart(2, "0")}T20:00`,
    notes: "",
    total_catches: id === 2 ? 0 : 1,
    mirror_count: id === 2 ? 0 : 1,
    common_count: 0,
    pb_weight_grams: id === 1 ? 17463 : id === 2 ? null : 11340,
    photo_count: id === 1 ? 2 : 0,
    swims_fished: 1,
    ...overrides,
  };
}

const DOVECOTE_DETAIL: SessionDetailDTO = {
  id: 1,
  lake_name: "Dovecote",
  start_time: "2026-12-14T18:30",
  end_time: "2026-12-16T13:42",
  notes: "Winter 48h session",
  active_stint: null,
  stints: [
    {
      id: 10,
      session_id: 1,
      swim_name: "Motorway Swim",
      started_at: "2026-12-14T18:30",
      ended_at: "2026-12-15T11:00",
    },
    {
      id: 11,
      session_id: 1,
      swim_name: "Point Swim",
      started_at: "2026-12-15T11:30",
      ended_at: "2026-12-16T13:42",
    },
  ],
  catches: [
    {
      id: 101,
      session_id: 1,
      swim_stint_id: 10,
      lake_name: "Dovecote",
      swim_name: "Motorway Swim",
      carp_type: "Mirror",
      rod: "Middle",
      weight_grams: 17463,
      caught_at: "2026-12-15T05:40",
      moon_illumination_pct: 86.6,
      moon_phase: "Waxing Gibbous",
      description: "Big scaly",
      notes: "Tight to reedbed",
      bait: "Cell Boilie",
      rig: "Ronnie Rig",
      air_pressure_hpa: 1008.0,
      pressure_trend: "Falling",
      wind_direction: "SW",
      wind_speed_mph: 12.0,
      temperature_c: 7.0,
      photo_key: "live/catches/pb.webp",
      moonrise_at: null,
      moonset_at: null,
    },
    {
      id: 102,
      session_id: 1,
      swim_stint_id: null,
      lake_name: "Dovecote",
      swim_name: "Legacy Peg",
      carp_type: "Common",
      rod: "Left",
      weight_grams: 9072,
      caught_at: "2026-12-15T16:10",
      moon_illumination_pct: 86.6,
      moon_phase: "Waxing Gibbous",
      description: "",
      notes: "Legacy catch without stint link",
      bait: "Krill Wafter",
      rig: null,
      air_pressure_hpa: null,
      pressure_trend: null,
      wind_direction: null,
      wind_speed_mph: null,
      temperature_c: null,
      photo_key: "live/catches/legacy.webp",
      moonrise_at: null,
      moonset_at: null,
    },
  ],
};

describe("Tab 2: SessionsTab", () => {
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

  it("paginates 10 sessions per page, filters by lake, and gates gold PB badge strictly to all-time PB", async () => {
    const user = userEvent.setup();
    const allItems = Array.from({ length: 12 }, (_, idx) => makeSessionSummary(idx + 1));
    const seenUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      seenUrls.push(url);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse({ summary: { personal_best_grams: 17463 } });
      }
      if (url.includes("/api/sessions?")) {
        const parsed = new URL(url, "http://localhost");
        const lake = parsed.searchParams.get("lake_name");
        const limit = Number(parsed.searchParams.get("limit") ?? 10);
        const offset = Number(parsed.searchParams.get("offset") ?? 0);
        const filtered = lake ? allItems.filter((i) => i.lake_name === lake) : allItems;
        return jsonResponse({
          items: filtered.slice(offset, offset + limit),
          total: filtered.length,
          limit,
          offset,
          has_more: offset + limit < filtered.length,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <SessionsTab />
      </AppProvider>,
    );

    expect(await screen.findByTestId("sessions-results-summary")).toHaveTextContent(
      "Showing 1–10 of 12 sessions",
    );
    expect(screen.getByTestId("sessions-page-indicator")).toHaveTextContent("1 / 2");

    // Only session 1 matches true all-time PB (17463g)
    expect(await screen.findByTestId("session-pb-1")).toBeInTheDocument();
    expect(screen.queryByTestId("session-pb-3")).not.toBeInTheDocument();
    expect(screen.getByTestId("session-card-2")).toHaveTextContent("BLANK");
    expect(screen.getByTestId("session-card-3")).toHaveTextContent("Best 25 lb 0 oz");

    // Next page requests offset=10
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByTestId("sessions-results-summary")).toHaveTextContent(
      "Showing 11–12 of 12 sessions",
    );
    expect(seenUrls.some((u) => u.includes("offset=10"))).toBe(true);

    // Filtering by lake resets to page 1
    await user.click(screen.getByRole("tab", { name: "Pit 2" }));
    expect(await screen.findByTestId("sessions-results-summary")).toHaveTextContent(
      "Showing 1–6 of 6 sessions",
    );
    expect(screen.getByTestId("sessions-page-indicator")).toHaveTextContent("1 / 1");
  });

  it("opens detail swim-timeline ledger, renders unassigned catch fallback, opens PhotoLightbox, and deletes back to list", async () => {
    const user = userEvent.setup();
    let deleted = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const req = input instanceof Request ? input : null;
      const url = typeof input === "string" ? input : req ? req.url : String(input);
      const method = req?.method ?? "GET";

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse({ summary: { personal_best_grams: 17463 } });
      }
      if (url.includes("/api/sessions/1") && method === "DELETE") {
        deleted = true;
        return jsonResponse({
          session_id: 1,
          sessions_deleted: 1,
          swim_stints_deleted: 2,
          catches_deleted: 2,
          deleted_photos: 2,
        });
      }
      if (url.includes("/api/sessions/1")) {
        return jsonResponse(DOVECOTE_DETAIL);
      }
      if (url.includes("/api/sessions")) {
        const items = deleted ? [] : [makeSessionSummary(1)];
        return jsonResponse({
          items,
          total: items.length,
          limit: 10,
          offset: 0,
          has_more: false,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <SessionsTab />
      </AppProvider>,
    );

    const card = await screen.findByTestId("session-card-1");
    await user.click(card);

    expect(await screen.findByTestId("sessions-detail-view")).toBeInTheDocument();
    expect(screen.getByText("1. Motorway Swim")).toBeInTheDocument();
    expect(screen.getByText("2. Point Swim")).toBeInTheDocument();
    expect(screen.getByText("No fish landed in this swim")).toBeInTheDocument();
    expect(screen.getByText("Unassigned Swim (1)")).toBeInTheDocument();
    expect(screen.getByText("SW 12 mph • 7°C")).toBeInTheDocument();

    // Open PhotoLightbox across both session photos
    await user.click(screen.getByRole("button", { name: /Open full-screen photo for 38 lb 8 oz Mirror/i }));
    expect(screen.getByTestId("photo-lightbox")).toBeInTheDocument();
    expect(screen.getByTestId("lightbox-counter")).toHaveTextContent("1 / 2");
    await user.click(screen.getByRole("button", { name: "Close photo lightbox" }));

    // Edit Session -> 2-step Delete returns cleanly to List View (empty state)
    await user.click(screen.getByRole("button", { name: "Edit" }));
    expect(await screen.findByTestId("edit-session-sheet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete Session" }));
    await user.click(screen.getByRole("button", { name: "Confirm Delete" }));

    await waitFor(() => {
      expect(screen.getByTestId("sessions-list-view")).toBeInTheDocument();
      expect(screen.getByTestId("sessions-empty-state")).toBeInTheDocument();
    });
  });

  it("shows cached read-only sessions and queued shortcut banner when offline", async () => {
    Object.defineProperty(window.navigator, "onLine", {
      value: false,
      configurable: true,
    });
    saveCachedSessions({
      items: [makeSessionSummary(1), makeSessionSummary(2)],
      total: 2,
      lakeFilter: null,
      savedAt: "2026-12-28T10:00:00Z",
    });
    saveOfflineQueue([
      createCatchEvent({
        lakeName: "Dovecote",
        swimName: "Point",
        carpType: "Mirror",
        rod: "Middle",
        weightGrams: 12000,
      }),
    ]);

    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Offline"));

    render(
      <AppProvider>
        <SessionsTab />
      </AppProvider>,
    );

    expect(await screen.findByTestId("sessions-offline-cache-banner")).toHaveTextContent(
      "Offline — showing cached sessions",
    );
    expect(screen.getByText(/1 queued offline entry waiting to sync/i)).toBeInTheDocument();
    expect(screen.getByTestId("session-card-1")).toBeInTheDocument();
    expect(screen.getByTestId("session-card-2")).toBeInTheDocument();
  });
});
