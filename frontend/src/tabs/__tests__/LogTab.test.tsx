import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import type {
  BootstrapResponse,
  CatchDTO,
  SessionDetailDTO,
  SwimStintDTO,
} from "../../api/client";
import {
  OFFLINE_QUEUE_STORAGE_KEY,
  saveOfflineContext,
  saveOfflineMeta,
} from "../../offline/queueStore";
import { resetServiceWorkerRegistrationForTests } from "../../offline/registerSw";
import { lbOzToGrams } from "../../utils/formatting";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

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
      swims_by_lake: {
        Dovecote: ["Motorway Swim", "Point Swim"],
        "Pit 2": ["Reeds"],
      },
      baits: ["Cell Boilie", "Krill Wafter"],
      rigs: ["Ronnie Rig", "Blowback"],
    },
    demo_nlq_remaining: null,
    ...overrides,
  };
}

const STINT_POINT: SwimStintDTO = {
  id: 11,
  session_id: 7,
  swim_name: "Point Swim",
  started_at: "2026-12-26T14:00",
  ended_at: "2026-12-27T06:00",
};

const STINT_MOTORWAY: SwimStintDTO = {
  id: 12,
  session_id: 7,
  swim_name: "Motorway Swim",
  started_at: "2026-12-27T06:00",
  ended_at: null,
};

describe("Tab 1: LogTab & Unified Offline Engine", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
    resetServiceWorkerRegistrationForTests();
    Object.defineProperty(window.navigator, "onLine", {
      value: true,
      configurable: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("handles Idle -> Start Session -> Quick Catch -> Stint Mismatch reassignment online", async () => {
    const user = userEvent.setup();
    let activeSession: SessionDetailDTO | null = null;
    const loggedCatchPayloads: Record<string, unknown>[] = [];
    let reassignedStintId: number | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            active_session: activeSession
              ? {
                  id: activeSession.id,
                  lake_name: activeSession.lake_name,
                  start_time: activeSession.start_time,
                  end_time: activeSession.end_time,
                  notes: activeSession.notes,
                  active_stint: activeSession.active_stint,
                }
              : null,
          }),
        );
      }
      if (url.includes("/api/offline/context")) {
        return jsonResponse({ enabled: false, context: null });
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      if (url.includes("/api/sessions/active") && method === "GET") {
        return jsonResponse(activeSession);
      }
      if (url.endsWith("/api/sessions") && method === "POST") {
        activeSession = {
          id: 7,
          lake_name: "Dovecote",
          start_time: "2026-12-27T06:00",
          end_time: null,
          notes: "",
          active_stint: STINT_MOTORWAY,
          stints: [STINT_POINT, STINT_MOTORWAY],
          catches: [],
        };
        return jsonResponse(activeSession, 201);
      }
      if (url.endsWith("/api/catches") && method === "POST") {
        const req = input as Request;
        const payload = (await req.clone().json()) as Record<string, unknown>;
        loggedCatchPayloads.push(payload);
        const createdCatch: CatchDTO = {
          id: 99,
          session_id: 7,
          swim_stint_id: 12,
          lake_name: "Dovecote",
          swim_name: "Motorway Swim",
          carp_type: "Common",
          rod: "Right",
          weight_grams: Number(payload.weight_grams),
          caught_at: String(payload.caught_at),
          moon_illumination_pct: 50,
          moon_phase: "First Quarter",
          description: "",
          notes: "",
          bait: null,
          rig: null,
          air_pressure_hpa: null,
          pressure_trend: null,
          wind_direction: null,
          wind_speed_mph: null,
          temperature_c: null,
          photo_key: null,
          moonrise_at: null,
          moonset_at: null,
        };
        if (activeSession) {
          activeSession = { ...activeSession, catches: [createdCatch] };
        }
        return jsonResponse(
          {
            catch: createdCatch,
            stint_mismatch: STINT_POINT,
            notices: [],
            deleted_photos: 0,
          },
          201,
        );
      }
      if (url.includes("/api/catches/99") && method === "PATCH") {
        const req = input as Request;
        const body = (await req.clone().json()) as { swim_stint_id?: number };
        reassignedStintId = body.swim_stint_id ?? null;
        const updated = {
          ...(activeSession?.catches?.[0] as CatchDTO),
          swim_stint_id: 11,
          swim_name: "Point Swim",
        };
        if (activeSession) {
          activeSession = { ...activeSession, catches: [updated] };
        }
        return jsonResponse({
          catch: updated,
          stint_mismatch: null,
          notices: [],
          deleted_photos: 0,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    // Idle view renders Start Session card
    expect(await screen.findByTestId("log-idle-view")).toBeInTheDocument();
    await user.type(screen.getByRole("combobox", { name: /Lake/i }), "Dovecote");
    await user.type(screen.getByRole("combobox", { name: /Starting Swim/i }), "Motorway Swim");
    await user.click(screen.getByRole("button", { name: "START SESSION" }));

    // Active logger appears
    expect(await screen.findByTestId("log-active-view")).toBeInTheDocument();

    // Select Common + Right rod + step weight +4 oz (15 lb 04 oz = 6917 g)
    await user.click(screen.getByRole("button", { name: "Common" }));
    await user.click(screen.getByRole("button", { name: "Right" }));
    await user.click(screen.getByRole("button", { name: "Increase weight" }));
    await user.click(screen.getByRole("button", { name: "LOG CATCH" }));

    // Verify canonical integer weight_grams submitted
    await waitFor(() => expect(loggedCatchPayloads).toHaveLength(1));
    expect(loggedCatchPayloads[0]?.carp_type).toBe("Common");
    expect(loggedCatchPayloads[0]?.rod).toBe("Right");
    expect(loggedCatchPayloads[0]?.weight_grams).toBe(lbOzToGrams(15, 4));

    // StintMismatchSheet opens automatically and reassigns to Point Swim
    const mismatchDialog = await screen.findByTestId("stint-mismatch-sheet");
    expect(within(mismatchDialog).getByText("Time Match")).toBeInTheDocument();
    await user.click(within(mismatchDialog).getByRole("button", { name: "LOG TO POINT SWIM" }));

    await waitFor(() => expect(reassignedStintId).toBe(11));
    expect(screen.getByTestId("log-feedback")).toHaveTextContent(
      "Reassigned catch to Point Swim.",
    );
  });

  it("defers photo upload until LOG CATCH and saves catch cleanly with notice if photo upload fails", async () => {
    const user = userEvent.setup();
    let photoUploadCount = 0;
    let catchPostCount = 0;

    const activeDetail: SessionDetailDTO = {
      id: 7,
      lake_name: "Dovecote",
      start_time: "2026-12-27T06:00",
      end_time: null,
      notes: "",
      active_stint: STINT_MOTORWAY,
      stints: [STINT_MOTORWAY],
      catches: [],
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            active_session: {
              id: 7,
              lake_name: "Dovecote",
              start_time: "2026-12-27T06:00",
              end_time: null,
              notes: "",
              active_stint: STINT_MOTORWAY,
            },
          }),
        );
      }
      if (url.includes("/api/sessions/active")) {
        return jsonResponse(activeDetail);
      }
      if (url.includes("/api/offline/context") || url.includes("/api/conditions/lakes")) {
        return jsonResponse({ enabled: false, context: null, lakes: [] });
      }
      if (url.includes("/api/photos") && method === "POST") {
        photoUploadCount += 1;
        return jsonResponse({ detail: "R2 storage timeout" }, 503);
      }
      if (url.endsWith("/api/catches") && method === "POST") {
        catchPostCount += 1;
        const createdCatch: CatchDTO = {
          id: 101,
          session_id: 7,
          swim_stint_id: 12,
          lake_name: "Dovecote",
          swim_name: "Motorway Swim",
          carp_type: "Mirror",
          rod: "Middle",
          weight_grams: lbOzToGrams(15, 0),
          caught_at: "2026-12-27T12:00",
          moon_illumination_pct: 50,
          moon_phase: "First Quarter",
          description: "",
          notes: "",
          bait: null,
          rig: null,
          air_pressure_hpa: null,
          pressure_trend: null,
          wind_direction: null,
          wind_speed_mph: null,
          temperature_c: null,
          photo_key: null,
          moonrise_at: null,
          moonset_at: null,
        };
        return jsonResponse({
          catch: createdCatch,
          stint_mismatch: null,
          notices: [],
          deleted_photos: 0,
        }, 201);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);
    expect(await screen.findByTestId("log-active-view")).toBeInTheDocument();

    // Expand Details & Auto-Fields and pick a photo — verify ZERO upload before LOG CATCH
    await user.click(screen.getByRole("button", { name: /Details & Auto-Fields/i }));
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(fileInput, new File(["img"], "mirror.jpg", { type: "image/jpeg" }));
    expect(photoUploadCount).toBe(0);

    // Tap LOG CATCH -> attempts photo upload (503) -> still saves catch with clear notice
    await user.click(screen.getByRole("button", { name: "LOG CATCH" }));
    await waitFor(() => expect(catchPostCount).toBe(1));
    expect(photoUploadCount).toBe(1);
    expect(screen.getByTestId("log-feedback")).toHaveTextContent(
      /Catch saved without photo.*attach it in Edit once online/i,
    );
  });

  it("cold-boots offline from cached snapshot, queues catch with amber QUEUED badge & photo hint, and auto-syncs on reconnect", async () => {
    const user = userEvent.setup();

    // Seed cached Live snapshot BEFORE mounting with zero signal
    saveOfflineContext({
      active_session: {
        session_id: 7,
        lake_name: "Dovecote",
        swim_name: "Motorway Swim",
        start_time: "2026-12-27T06:00",
      },
      known_lakes: ["Dovecote"],
      known_swims_by_lake: { Dovecote: ["Motorway Swim", "Point Swim"] },
      all_swims: ["Motorway Swim", "Point Swim"],
      known_baits: ["Cell Boilie"],
      known_rigs: ["Ronnie Rig"],
      primary_unit: "lb",
      updated_at: "2026-12-27T06:05:00Z",
    });
    saveOfflineMeta({
      is_test_mode: false,
      environment_label: "Live",
      saved_at: "2026-12-27T06:05:00Z",
    });

    Object.defineProperty(window.navigator, "onLine", {
      value: false,
      configurable: true,
    });

    let serverOnline = false;
    let syncCalledWithEvents: Array<{ event_id: string; type: string }> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (!serverOnline) {
        throw new TypeError("NetworkError when attempting to fetch resource.");
      }

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            active_session: {
              id: 7,
              lake_name: "Dovecote",
              start_time: "2026-12-27T06:00",
              end_time: null,
              notes: "",
              active_stint: STINT_MOTORWAY,
            },
          }),
        );
      }
      if (url.includes("/api/sessions/active")) {
        return jsonResponse({
          id: 7,
          lake_name: "Dovecote",
          start_time: "2026-12-27T06:00",
          end_time: null,
          notes: "",
          active_stint: STINT_MOTORWAY,
          stints: [STINT_MOTORWAY],
          catches: [],
        });
      }
      if (url.includes("/api/offline/context") || url.includes("/api/conditions/lakes")) {
        return jsonResponse({ enabled: false, context: null, lakes: [] });
      }
      if (url.includes("/api/offline/sync") && method === "POST") {
        const req = input as Request;
        const body = (await req.clone().json()) as {
          events: Array<{ event_id: string; type: string; weight_grams?: number }>;
        };
        syncCalledWithEvents = body.events;
        const ev = body.events[0]!;
        return jsonResponse({
          total_received: 1,
          synced: [
            {
              event_id: ev.event_id,
              event_type: "catch",
              label: "Mirror",
              timestamp: "2026-12-27T11:00",
              weather_enriched: true,
              carp_type: "Mirror",
              weight_grams: ev.weight_grams ?? lbOzToGrams(15, 0),
              rod: "Middle",
            },
          ],
          duplicates: [],
          failed: [],
          clearable_event_ids: [ev.event_id],
          synced_count: 1,
          duplicate_count: 0,
          failed_count: 0,
          has_activity: true,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    // Cold-boots straight into Active Log view despite network failure
    expect(await screen.findByTestId("log-active-view")).toBeInTheDocument();
    expect(screen.getByTestId("connection-badge")).toHaveTextContent("Offline");

    // Expand Details drawer -> shows exact offline photo defer message
    await user.click(screen.getByRole("button", { name: /Details & Auto-Fields/i }));
    expect(screen.getByTestId("offline-photo-hint")).toHaveTextContent(
      "Offline — save catch now and attach photo in Edit once online.",
    );

    // Queue a catch offline
    await user.click(screen.getByRole("button", { name: "QUEUE CATCH OFFLINE" }));
    expect(await screen.findByTestId("queue-badge")).toHaveTextContent("1 queued");
    expect(within(screen.getByTestId("recent-session-catches")).getByText("QUEUED")).toBeInTheDocument();
    expect(window.localStorage.getItem(OFFLINE_QUEUE_STORAGE_KEY)).toContain('"type":"catch"');

    // Reconnect -> automatically replays queue via POST /api/offline/sync & shows emerald toast
    serverOnline = true;
    await act(async () => {
      Object.defineProperty(window.navigator, "onLine", {
        value: true,
        configurable: true,
      });
      window.dispatchEvent(new Event("online"));
    });

    await waitFor(() => expect(syncCalledWithEvents).toHaveLength(1));
    expect(await screen.findByTestId("sync-toast")).toHaveTextContent(
      "Synced 15 lb 0 oz Mirror catch",
    );
    await waitFor(() => expect(screen.queryByTestId("queue-badge")).not.toBeInTheDocument());
  });
});
