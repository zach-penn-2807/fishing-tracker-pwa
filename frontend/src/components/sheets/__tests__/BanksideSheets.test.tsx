import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppProvider } from "../../../context/AppContext";
import type {
  BootstrapResponse,
  CatchDTO,
  SessionDetailDTO,
  SwimStintDTO,
} from "../../../api/client";
import { WeightPad, DEFAULT_WEIGHT_GRAMS_LB, DEFAULT_WEIGHT_GRAMS_KG } from "../../WeightPad";
import { EditCatchSheet } from "../EditCatchSheet";
import { EditSessionSheet } from "../EditSessionSheet";
import { EditStintSheet } from "../EditStintSheet";
import { MoveEndSessionSheet } from "../MoveEndSessionSheet";
import { StintMismatchSheet } from "../StintMismatchSheet";
import { lbOzToGrams } from "../../../utils/formatting";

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
    active_session: {
      id: 7,
      lake_name: "Dovecote",
      start_time: "2026-12-26T06:00",
      end_time: null,
      notes: "Initial note",
      active_stint: {
        id: 12,
        session_id: 7,
        swim_name: "Motorway Swim",
        started_at: "2026-12-26T06:00",
        ended_at: null,
      },
    },
    tackle: {
      lakes: ["Dovecote", "Pit 2"],
      swims_by_lake: { Dovecote: ["Motorway Swim", "Point Swim"] },
      baits: ["Cell Boilie", "Krill Wafter"],
      rigs: ["Ronnie Rig", "Blowback"],
    },
    demo_nlq_remaining: null,
    ...overrides,
  };
}

const SAMPLE_CATCH: CatchDTO = {
  id: 42,
  session_id: 7,
  swim_stint_id: 12,
  lake_name: "Dovecote",
  swim_name: "Motorway Swim",
  carp_type: "Mirror",
  rod: "Middle",
  weight_grams: lbOzToGrams(24, 8),
  caught_at: "2026-12-26T14:20",
  moon_illumination_pct: 72.5,
  moon_phase: "Waxing Gibbous",
  description: "Dark mirror",
  notes: "Far margin",
  bait: "Cell Boilie",
  rig: "Ronnie Rig",
  air_pressure_hpa: 1012.4,
  pressure_trend: "Steady",
  wind_direction: "SW",
  wind_speed_mph: 9.0,
  temperature_c: 14.5,
  photo_key: "local/catches/abc.webp",
  moonrise_at: null,
  moonset_at: null,
};

const SAMPLE_STINTS: SwimStintDTO[] = [
  {
    id: 11,
    session_id: 7,
    swim_name: "Point Swim",
    started_at: "2026-12-25T14:00",
    ended_at: "2026-12-26T06:00",
  },
  {
    id: 12,
    session_id: 7,
    swim_name: "Motorway Swim",
    started_at: "2026-12-26T06:00",
    ended_at: null,
  },
];

describe("WeightPad & Bankside Sheets", () => {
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

  it("steps WeightPad by 4 oz in lb/oz mode and 0.10 kg in kg mode with canonical integer grams", async () => {
    const user = userEvent.setup();
    const onChangeLb = vi.fn();

    const { rerender } = render(
      <WeightPad valueGrams={DEFAULT_WEIGHT_GRAMS_LB} onChangeGrams={onChangeLb} unit="lb" />,
    );

    await user.click(screen.getByRole("button", { name: "Increase weight" }));
    expect(onChangeLb).toHaveBeenLastCalledWith(lbOzToGrams(15, 4));

    await user.click(screen.getByRole("button", { name: "Decrease weight" }));
    expect(onChangeLb).toHaveBeenLastCalledWith(lbOzToGrams(14, 12));

    const onChangeKg = vi.fn();
    rerender(
      <WeightPad valueGrams={DEFAULT_WEIGHT_GRAMS_KG} onChangeGrams={onChangeKg} unit="kg" />,
    );

    await user.click(screen.getByRole("button", { name: "Increase weight" }));
    expect(onChangeKg).toHaveBeenLastCalledWith(7100);

    await user.click(screen.getByRole("button", { name: "Decrease weight" }));
    expect(onChangeKg).toHaveBeenLastCalledWith(6900);
  });

  it("EditCatchSheet sends sentinel-safe minimal PATCH, handles non-blocking photo failure, and enforces 2-step delete", async () => {
    const user = userEvent.setup();
    let capturedPatchBody: Record<string, unknown> | null = null;
    let deletedCatchId: number | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/offline/context") || url.includes("/api/conditions/lakes")) {
        return jsonResponse({ enabled: false, context: null, lakes: [] });
      }
      if (url.includes("/api/photos") && method === "POST") {
        return jsonResponse({ detail: "Photo is too large (max 10 MB)." }, 413);
      }
      if (url.includes("/api/catches/42") && method === "PATCH") {
        const req = input as Request;
        capturedPatchBody = (await req.clone().json()) as Record<string, unknown>;
        return jsonResponse({
          catch: { ...SAMPLE_CATCH, rod: "Left" },
          stint_mismatch: null,
          notices: [],
          deleted_photos: 0,
        });
      }
      if (url.includes("/api/catches/42") && method === "DELETE") {
        deletedCatchId = 42;
        return jsonResponse({ catch_id: 42, deleted_rows: 1, deleted_photos: 1 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const onSaved = vi.fn();
    const onDeleted = vi.fn();
    const onClose = vi.fn();

    render(
      <AppProvider>
        <EditCatchSheet
          open={true}
          onClose={onClose}
          catchRecord={SAMPLE_CATCH}
          stints={SAMPLE_STINTS}
          knownBaits={["Cell Boilie"]}
          knownRigs={["Ronnie Rig"]}
          onSaved={onSaved}
          onDeleted={onDeleted}
        />
      </AppProvider>,
    );

    // Wait for bootstrap
    await waitFor(() => expect(screen.getByRole("button", { name: "SAVE CATCH" })).toBeEnabled());

    // Change ONLY rod to Left + attach a photo that fails 413
    await user.click(screen.getByRole("button", { name: "Left" }));
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(fileInput, new File(["huge"], "huge.jpg", { type: "image/jpeg" }));

    await user.click(screen.getByRole("button", { name: "SAVE CATCH" }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    // Sentinel-safe minimal PATCH: ONLY rod was sent (caught_at, weight_grams, photo_key untouched!)
    expect(capturedPatchBody).toEqual({ rod: "Left" });
    expect(onSaved.mock.calls[0]?.[0].notices[0]).toContain("Catch changes saved without new photo");

    // Two-step delete confirmation
    await user.click(screen.getByRole("button", { name: "Delete Catch" }));
    expect(deletedCatchId).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm Delete" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Confirm Delete" }));
    await waitFor(() => expect(deletedCatchId).toBe(42));
    expect(onDeleted).toHaveBeenCalledWith(42);
  });

  it("MoveEndSessionSheet saves Final Session Notes via PATCH before POST /end after 2-step confirm", async () => {
    const user = userEvent.setup();
    const callOrder: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/offline/context") || url.includes("/api/conditions/lakes")) {
        return jsonResponse({ enabled: false, context: null, lakes: [] });
      }
      if (url.includes("/api/sessions/7/end") && method === "POST") {
        callOrder.push("POST /end");
        return jsonResponse({
          id: 7,
          lake_name: "Dovecote",
          start_time: "2026-12-26T06:00",
          end_time: "2026-12-27T17:00",
          notes: "Packed up after sunset",
          active_stint: null,
          stints: SAMPLE_STINTS,
          catches: [SAMPLE_CATCH],
        });
      }
      if (url.includes("/api/sessions/7") && method === "PATCH") {
        const req = input as Request;
        const body = (await req.clone().json()) as { notes?: string };
        callOrder.push(`PATCH notes=${body.notes}`);
        return jsonResponse({
          id: 7,
          lake_name: "Dovecote",
          start_time: "2026-12-26T06:00",
          end_time: null,
          notes: body.notes ?? "",
          active_stint: SAMPLE_STINTS[1],
          stints: SAMPLE_STINTS,
          catches: [SAMPLE_CATCH],
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const sessionDetail: SessionDetailDTO = {
      id: 7,
      lake_name: "Dovecote",
      start_time: "2026-12-26T06:00",
      end_time: null,
      notes: "Initial note",
      active_stint: SAMPLE_STINTS[1] ?? null,
      stints: SAMPLE_STINTS,
      catches: [SAMPLE_CATCH],
    };

    const onEnded = vi.fn();

    render(
      <AppProvider>
        <MoveEndSessionSheet
          open={true}
          onClose={vi.fn()}
          initialTab="end"
          activeSession={{
            session_id: 7,
            lake_name: "Dovecote",
            swim_name: "Motorway Swim",
            start_time: "2026-12-26T06:00",
            is_offline_only: false,
          }}
          sessionDetail={sessionDetail}
          swimOptions={["Motorway Swim", "Point Swim"]}
          onSwitched={vi.fn()}
          onEnded={onEnded}
        />
      </AppProvider>,
    );

    const notesBox = await screen.findByLabelText("Final Session Notes");
    await user.clear(notesBox);
    await user.type(notesBox, "Packed up after sunset");

    // Step 1 arms confirmation
    await user.click(screen.getByRole("button", { name: "END SESSION" }));
    expect(callOrder).toEqual([]);

    // Step 2 executes PATCH notes -> POST /end
    await user.click(screen.getByRole("button", { name: "CONFIRM END SESSION" }));
    await waitFor(() => expect(onEnded).toHaveBeenCalledTimes(1));
    expect(callOrder).toEqual(["PATCH notes=Packed up after sunset", "POST /end"]);
  });

  it("EditSessionSheet and EditStintSheet support explicit-null reopen", async () => {
    const user = userEvent.setup();
    let sessionPatch: Record<string, unknown> | null = null;
    let stintPatch: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/offline/context") || url.includes("/api/conditions/lakes")) {
        return jsonResponse({ enabled: false, context: null, lakes: [] });
      }
      if (url.includes("/api/sessions/7") && method === "PATCH") {
        const req = input as Request;
        sessionPatch = (await req.clone().json()) as Record<string, unknown>;
        return jsonResponse({
          id: 7,
          lake_name: "Dovecote",
          start_time: "2026-12-25T14:00",
          end_time: null,
          notes: "",
          active_stint: null,
          stints: [],
          catches: [],
        });
      }
      if (url.includes("/api/stints/11") && method === "PATCH") {
        const req = input as Request;
        stintPatch = (await req.clone().json()) as Record<string, unknown>;
        return jsonResponse({ ...SAMPLE_STINTS[0], ended_at: null });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const onSessionSaved = vi.fn();
    const { unmount } = render(
      <AppProvider>
        <EditSessionSheet
          open={true}
          onClose={vi.fn()}
          session={{
            id: 7,
            lake_name: "Dovecote",
            start_time: "2026-12-25T14:00",
            end_time: "2026-12-26T16:00",
            notes: "",
          }}
          knownLakes={["Dovecote"]}
          onSaved={onSessionSaved}
          onDeleted={vi.fn()}
        />
      </AppProvider>,
    );

    await user.click(await screen.findByRole("button", { name: "Reopen Session" }));
    await user.click(screen.getByRole("button", { name: "SAVE SESSION" }));
    await waitFor(() => expect(onSessionSaved).toHaveBeenCalledTimes(1));
    expect(sessionPatch).toEqual({ end_time: null });

    unmount();

    const onStintSaved = vi.fn();
    render(
      <AppProvider>
        <EditStintSheet
          open={true}
          onClose={vi.fn()}
          stint={SAMPLE_STINTS[0]!}
          knownSwims={["Point Swim"]}
          onSaved={onStintSaved}
          onDeleted={vi.fn()}
        />
      </AppProvider>,
    );

    await user.click(await screen.findByRole("button", { name: "Reopen Stint" }));
    await user.click(screen.getByRole("button", { name: "SAVE STINT" }));
    await waitFor(() => expect(onStintSaved).toHaveBeenCalledTimes(1));
    expect(stintPatch).toEqual({ ended_at: null });
  });

  it("StintMismatchSheet highlights Time Match, reassigns via PATCH, and supports Adjust Catch Time Instead", async () => {
    const user = userEvent.setup();
    let patchBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      if (url.includes("/api/catches/42") && method === "PATCH") {
        const req = input as Request;
        patchBody = (await req.clone().json()) as Record<string, unknown>;
        return jsonResponse({
          catch: { ...SAMPLE_CATCH, swim_stint_id: 11, swim_name: "Point Swim" },
          stint_mismatch: null,
          notices: [],
          deleted_photos: 0,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const onReassigned = vi.fn();
    const onAdjustTime = vi.fn();

    render(
      <StintMismatchSheet
        open={true}
        onClose={vi.fn()}
        catchRecord={SAMPLE_CATCH}
        suggestedStint={SAMPLE_STINTS[0]!}
        sessionStints={SAMPLE_STINTS}
        onReassigned={onReassigned}
        onAdjustTime={onAdjustTime}
      />,
    );

    expect(screen.getByText("Time Match")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "LOG TO POINT SWIM" }));

    await waitFor(() => expect(onReassigned).toHaveBeenCalledTimes(1));
    expect(patchBody).toEqual({ swim_stint_id: 11 });

    await user.click(screen.getByRole("button", { name: "Adjust Catch Time Instead" }));
    expect(onAdjustTime).toHaveBeenCalledWith(SAMPLE_CATCH);
  });
});
