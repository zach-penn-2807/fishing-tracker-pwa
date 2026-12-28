import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BootstrapResponse, DevToolsStatusDTO } from "../../api/client";
import { AppProvider } from "../../context/AppContext";
import {
  OFFLINE_QUEUE_STORAGE_KEY,
  saveCachedConditionsLakes,
} from "../../offline/queueStore";
import { MoreTab } from "../MoreTab";

function jsonResponse(body: unknown, status = 200, headers?: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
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
      storage: "Turso Cloud",
      media: "Cloudflare R2",
      nlq: "AI Explore Ready",
    },
    active_session: null,
    tackle: {
      lakes: ["Dovecote", "Willow Pool"],
      swims_by_lake: { Dovecote: ["Motorway Swim"], "Willow Pool": ["Margin"] },
      baits: ["Krill Wafter"],
      rigs: ["Ronnie Rig"],
    },
    demo_nlq_remaining: null,
    ...overrides,
  };
}

function makeStatus(overrides: Partial<DevToolsStatusDTO> = {}): DevToolsStatusDTO {
  return {
    public_demo_enabled: false,
    is_demo_mode: false,
    is_test_mode: false,
    environment_label: "Live",
    storage_status: "Turso Cloud • Ready",
    media_status: "Cloudflare R2 • Ready",
    nlq_status: "AI Explore Ready",
    session_count: 10,
    catch_count: 20,
    is_empty: false,
    missing_weather_count: 4,
    capabilities: {
      can_switch_environment: true,
      can_mutate_sandbox: false,
      can_run_weather_backfill: true,
      can_import: true,
    },
    ...overrides,
  };
}

function renderMoreTab() {
  return render(
    <AppProvider>
      <MoreTab />
    </AppProvider>,
  );
}

describe("Tab 5: MoreTab", () => {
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

  it("renders configured & unconfigured lakes, supports 2-step delete, and runs weather backfill with partial failure + unconfigured lake CTA", async () => {
    const user = userEvent.setup();
    let deletedLake: string | null = null;
    let lakes = [
      { lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 },
      { lake: "Willow Pool", configured: false, latitude: null, longitude: null },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes });
      if (url.includes("/api/dev-tools/status")) return jsonResponse(makeStatus());
      if (url.includes("/api/lakes/locations/Dovecote") && method === "DELETE") {
        deletedLake = "Dovecote";
        lakes = lakes.map((l) =>
          l.lake === "Dovecote"
            ? { lake: "Dovecote", configured: false, latitude: null, longitude: null }
            : l,
        );
        return jsonResponse({ lake: "Dovecote", deleted_rows: 1 });
      }
      if (url.includes("/api/dev-tools/weather/backfill") && method === "POST") {
        return jsonResponse({
          total_candidates: 4,
          weather_updated: 2,
          moon_updated: 4,
          failed_weather: 1,
          skipped_no_location: 1,
          unconfigured_lakes: ["Willow Pool"],
          api_calls: 2,
          summary: "Updated 2 catch(es); 1 failed; 1 skipped (missing coords).",
        });
      }
      return jsonResponse({}, 404);
    });

    renderMoreTab();

    // Lakes & honest catch backfill readout visible front-and-center
    expect(await screen.findByTestId("lake-row-Dovecote")).toHaveTextContent(
      "52.04° N, 0.76° W • ~1 km",
    );
    expect(screen.getByTestId("lake-row-Willow Pool")).toHaveTextContent("No coords");
    expect(await screen.findByTestId("backfill-readout")).toHaveTextContent(
      "16 / 20 catches",
    );

    // All 3 accordions start collapsed
    expect(screen.queryByTestId("acc-env-body")).not.toBeInTheDocument();
    expect(screen.queryByTestId("acc-json-body")).not.toBeInTheDocument();
    expect(screen.queryByTestId("acc-owner-body")).not.toBeInTheDocument();

    // Weather Backfill surfaces partial failure + unconfigured lake quick-add
    await user.click(screen.getByRole("button", { name: "Backfill Missing Weather (4)" }));
    expect(await screen.findByTestId("backfill-report")).toHaveTextContent(
      "Updated 2 catch(es); 1 failed; 1 skipped (missing coords).",
    );
    expect(screen.getByRole("button", { name: "Retry 1 Remaining" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Coords: Willow Pool" })).toBeInTheDocument();

    // Two-step lake coordinate delete
    await user.click(screen.getByRole("button", { name: "Remove" }));
    expect(deletedLake).toBeNull();
    await user.click(screen.getByRole("button", { name: "Confirm Remove" }));
    await waitFor(() => expect(deletedLake).toBe("Dovecote"));
    expect(await screen.findByText("Removed coordinates for Dovecote.")).toBeInTheDocument();
  });

  it("blocks Live/Test switching when offline queue has pending items, and guards Live Clear Sandbox", async () => {
    const user = userEvent.setup();
    let switchedMode: string | null = null;
    window.localStorage.setItem(
      OFFLINE_QUEUE_STORAGE_KEY,
      JSON.stringify([
        {
          event_id: "off_1",
          type: "catch",
          timestamp: "2026-06-10T12:00",
          caught_at: "2026-06-10T12:00",
          carp_type: "Mirror",
          rod: "Left",
          weight_grams: 12000,
        },
      ]),
    );

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/dev-tools/status")) return jsonResponse(makeStatus());
      if (url.includes("/api/dev-tools/environment")) {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        switchedMode = body.mode ?? null;
        return jsonResponse({ mode: body.mode, message: "Switched.", status: makeStatus() });
      }
      return jsonResponse({}, 404);
    });

    renderMoreTab();
    await screen.findByTestId("more-tab");

    await user.click(screen.getByRole("button", { name: /Environment & Sandbox/i }));
    expect(await screen.findByTestId("env-queue-guard-banner")).toHaveTextContent(
      "Pending Offline Queue (1)",
    );
    expect(screen.getByRole("button", { name: "Test Sandbox" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Seed Sandbox" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Clear Sandbox" })).toBeDisabled();
    expect(switchedMode).toBeNull();
  });

  it("switches Live -> Test when queue is empty and allows Test Seed + 2-step Clear", async () => {
    const user = userEvent.setup();
    let isTest = false;
    let isEmpty = false;
    let clearCalled = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            is_test_mode: isTest,
            environment_label: isTest ? "Test" : "Live",
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/dev-tools/status")) {
        return jsonResponse(
          makeStatus({
            is_test_mode: isTest,
            environment_label: isTest ? "Test" : "Live",
            is_empty: isEmpty,
            capabilities: {
              can_switch_environment: true,
              can_mutate_sandbox: isTest,
              can_run_weather_backfill: true,
              can_import: true,
            },
          }),
        );
      }
      if (url.includes("/api/dev-tools/environment") && method === "POST") {
        isTest = true;
        return jsonResponse({
          mode: "test",
          message: "Switched active environment to Test Mode.",
          status: makeStatus({
            is_test_mode: true,
            environment_label: "Test",
            is_empty: isEmpty,
            capabilities: {
              can_switch_environment: true,
              can_mutate_sandbox: true,
              can_run_weather_backfill: true,
              can_import: true,
            },
          }),
        });
      }
      if (url.includes("/api/dev-tools/sandbox/seed") && method === "POST") {
        isEmpty = false;
        return jsonResponse({
          action: "seed",
          message: "Seeded Test database with 4 sessions.",
          sessions_inserted: 4,
          catches_inserted: 12,
          status: makeStatus({
            is_test_mode: true,
            environment_label: "Test",
            is_empty: false,
            session_count: 4,
            catch_count: 12,
            capabilities: {
              can_switch_environment: true,
              can_mutate_sandbox: true,
              can_run_weather_backfill: true,
              can_import: true,
            },
          }),
        });
      }
      if (url.includes("/api/dev-tools/sandbox/clear") && method === "POST") {
        clearCalled = true;
        isEmpty = true;
        return jsonResponse({
          action: "clear",
          message: "Test database cleared.",
          sessions_inserted: 0,
          catches_inserted: 0,
          status: makeStatus({
            is_test_mode: true,
            environment_label: "Test",
            is_empty: true,
            session_count: 0,
            catch_count: 0,
            capabilities: {
              can_switch_environment: true,
              can_mutate_sandbox: true,
              can_run_weather_backfill: true,
              can_import: true,
            },
          }),
        });
      }
      return jsonResponse({}, 404);
    });

    renderMoreTab();
    await screen.findByTestId("more-tab");
    await user.click(screen.getByRole("button", { name: /Environment & Sandbox/i }));

    await user.click(screen.getByRole("button", { name: "Test Sandbox" }));
    expect(
      await screen.findByText("Switched active environment to Test Mode."),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Seed Sandbox" }));
    expect(
      await screen.findByText("Seeded Test database with 4 sessions."),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear Sandbox" }));
    expect(clearCalled).toBe(false);
    await user.click(screen.getByRole("button", { name: "Confirm Clear" }));
    await waitFor(() => expect(clearCalled).toBe(true));
    expect(await screen.findByText("Test database cleared.")).toBeInTheDocument();
  });

  it("handles Demo zero-secret Owner Access, Shared Demo 429 countdown, and Protected Live lock", async () => {
    const user = userEvent.setup();

    // 1. Zero-Secret Public Demo
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            public_demo_enabled: true,
            is_demo_mode: true,
            owner_unlock_configured: false,
            environment_label: "Demo",
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/dev-tools/status")) {
        return jsonResponse(
          makeStatus({
            public_demo_enabled: true,
            is_demo_mode: true,
            environment_label: "Demo",
            capabilities: {
              can_switch_environment: false,
              can_mutate_sandbox: true,
              can_run_weather_backfill: false,
              can_import: false,
            },
          }),
        );
      }
      return jsonResponse({}, 404);
    });

    const { unmount } = renderMoreTab();
    await screen.findByTestId("more-tab");
    expect(screen.getByRole("button", { name: "Backfill Locked (Demo)" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /Environment & Sandbox/i }));
    expect(screen.getByTestId("env-demo-locked-banner")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Owner Access/i }));
    expect(screen.getByTestId("owner-zero-secret-demo")).toBeInTheDocument();
    unmount();

    // 2. Shared Demo with 429 lockout countdown
    fetchSpy.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            public_demo_enabled: true,
            is_demo_mode: true,
            owner_unlock_configured: true,
            environment_label: "Demo",
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/dev-tools/status")) return jsonResponse(makeStatus({ is_demo_mode: true }));
      if (url.includes("/api/auth/unlock")) {
        return jsonResponse(
          {
            success: false,
            message: "Too many failed attempts.",
            is_demo_mode: true,
            is_test_mode: false,
            lockout: { is_locked: true, failed_attempts: 3, remaining_seconds: 95 },
          },
          429,
          { "Retry-After": "95" },
        );
      }
      return jsonResponse({}, 404);
    });

    const r2 = renderMoreTab();
    await screen.findByTestId("more-tab");
    await user.click(screen.getByRole("button", { name: /Owner Access/i }));
    await user.type(screen.getByLabelText("Owner Passphrase"), "wrong-pass");
    await user.click(screen.getByRole("button", { name: "Unlock Live Mode" }));
    expect(await screen.findByTestId("more-lockout-countdown")).toHaveTextContent("1m 35s");
    r2.unmount();

    // 3. Protected Unlocked Live Mode lock button
    let lockCalled = false;
    fetchSpy.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            require_owner_auth: true,
            is_locked: false,
            environment_label: "Live",
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/dev-tools/status")) return jsonResponse(makeStatus());
      if (url.includes("/api/auth/lock")) {
        lockCalled = true;
        return jsonResponse({
          success: true,
          message: "Live Mode locked.",
          public_demo_enabled: false,
          require_owner_auth: true,
          is_locked: true,
          is_demo_mode: false,
          is_test_mode: false,
        });
      }
      return jsonResponse({}, 404);
    });

    renderMoreTab();
    await screen.findByTestId("more-tab");
    await user.click(screen.getByRole("button", { name: /Owner Access/i }));
    await user.click(screen.getByRole("button", { name: "Lock Live Mode" }));
    await waitFor(() => expect(lockCalled).toBe(true));
  });

  it("shows amber paused banner, cached lakes read-only, and disabled actions when offline", async () => {
    saveCachedConditionsLakes([
      { lake: "Pit 2", configured: true, latitude: 52.05, longitude: -0.71 },
    ]);
    Object.defineProperty(window.navigator, "onLine", {
      value: false,
      configurable: true,
    });

    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));

    renderMoreTab();
    expect(await screen.findByTestId("more-offline-banner")).toHaveTextContent(
      "Offline — Bankside Tools Paused",
    );
    expect(screen.getByTestId("lake-row-Pit 2")).toHaveTextContent(
      "52.05° N, 0.71° W • ~1 km",
    );
    expect(screen.getByRole("button", { name: "+ Add Lake" })).toBeDisabled();
    expect(screen.getByTestId("backfill-readout")).toHaveTextContent("Offline");
  });
});
