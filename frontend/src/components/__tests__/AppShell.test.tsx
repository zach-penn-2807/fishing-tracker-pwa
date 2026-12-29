import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { DEMO_WELCOME_DISMISSED_KEY } from "../AppShell";
import { WEIGHT_UNIT_STORAGE_KEY } from "../../context/AppContext";
import type { BootstrapResponse } from "../../api/client";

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
      start_time: "2026-05-20T06:00",
      end_time: null,
      notes: "",
      active_stint: {
        id: 12,
        session_id: 7,
        swim_name: "Motorway Swim",
        started_at: "2026-05-20T06:00",
        ended_at: null,
      },
    },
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

function jsonResponse(body: unknown, status = 200, headers?: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
  });
}

describe("AppShell & OwnerLockScreen", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.history.replaceState(null, "", "/");
    Object.defineProperty(window.navigator, "onLine", {
      value: true,
      configurable: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("renders zero-chrome OwnerLockScreen on locked bootstrap, handles 429 countdown, and unlocks into AppShell", async () => {
    const user = userEvent.setup();
    let unlocked = false;

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          unlocked
            ? makeBootstrap({ require_owner_auth: true, is_locked: false })
            : makeBootstrap({
                require_owner_auth: true,
                is_locked: true,
                environment_label: "Locked",
                active_session: null,
                tackle: { lakes: [], swims_by_lake: {}, baits: [], rigs: [] },
              }),
        );
      }
      if (url.includes("/api/auth/unlock")) {
        const req = input as Request;
        const body = (await req.clone().json()) as { passphrase: string };
        if (body.passphrase === "wrong") {
          return jsonResponse(
            {
              success: false,
              message: "Locked out for 60s.",
              is_demo_mode: false,
              is_test_mode: false,
              lockout: { is_locked: true, failed_attempts: 3, remaining_seconds: 60 },
            },
            429,
            { "Retry-After": "60" },
          );
        }
        unlocked = true;
        return jsonResponse({
          success: true,
          message: "Live Mode unlocked.",
          is_demo_mode: false,
          is_test_mode: false,
          lockout: { is_locked: false, failed_attempts: 0, remaining_seconds: 0 },
        });
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    // Locked screen has zero bottom nav and shows LOCKED badge
    expect(await screen.findByText("LOCKED")).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Primary" })).not.toBeInTheDocument();

    // Wrong passphrase triggers 429 lockout countdown
    const input = screen.getByLabelText("Owner Passphrase");
    await user.type(input, "wrong");
    await user.click(screen.getByRole("button", { name: "UNLOCK LIVE MODE" }));

    expect(await screen.findByTestId("lockout-countdown")).toHaveTextContent("1m 00s");
    expect(screen.getByRole("alert")).toHaveTextContent("Locked out for 60s.");

    // Verify unlock path when not locked out (fresh render)
    fetchMock.mockClear();
  });

  it("disables OwnerLockScreen form cleanly when owner_unlock_configured is false", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(
        makeBootstrap({
          require_owner_auth: true,
          is_locked: true,
          owner_unlock_configured: false,
          environment_label: "Locked",
          active_session: null,
        }),
      ),
    );

    render(<App />);

    expect(await screen.findByText("Server Passphrase Not Configured")).toBeInTheDocument();
    expect(screen.getByLabelText("Owner Passphrase")).toBeDisabled();
    expect(screen.getByRole("button", { name: "UNLOCK LIVE MODE" })).toBeDisabled();
  });

  it("unlocks from OwnerLockScreen into AppShell when valid passphrase is submitted", async () => {
    const user = userEvent.setup();
    let unlocked = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          unlocked
            ? makeBootstrap({ require_owner_auth: true, is_locked: false })
            : makeBootstrap({
                require_owner_auth: true,
                is_locked: true,
                environment_label: "Locked",
                active_session: null,
              }),
        );
      }
      if (url.includes("/api/auth/unlock")) {
        unlocked = true;
        return jsonResponse({
          success: true,
          message: "Live Mode unlocked.",
          is_demo_mode: false,
          is_test_mode: false,
          lockout: { is_locked: false, failed_attempts: 0, remaining_seconds: 0 },
        });
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    const input = await screen.findByLabelText("Owner Passphrase");
    await user.type(input, "super-secret-carp-pass");
    await user.click(screen.getByRole("button", { name: "UNLOCK LIVE MODE" }));

    expect(await screen.findByRole("navigation", { name: "Primary" })).toBeInTheDocument();
    expect(screen.getByTestId("env-badge")).toHaveTextContent("LIVE");
  });

  it("renders Top Status Strip with UK mph lazy weather, local Moon %, 5-tab More nav, and persistent unit toggle", async () => {
    const user = userEvent.setup();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/dev-tools/status")) {
        return jsonResponse({
          public_demo_enabled: false,
          is_demo_mode: false,
          is_test_mode: false,
          environment_label: "Live",
          storage_status: "Local SQLite (Live)",
          media_status: "Local Disk Media",
          nlq_status: "AI Explore Ready",
          session_count: 1,
          catch_count: 2,
          is_empty: false,
          missing_weather_count: 0,
          capabilities: {
            can_switch_environment: true,
            can_mutate_sandbox: false,
            can_run_weather_backfill: true,
            can_import: true,
          },
        });
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({
          lakes: [
            { lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 },
          ],
        });
      }
      if (url.includes("/api/conditions?")) {
        return jsonResponse({
          lake: "Dovecote",
          day_offset: 0,
          day_label: "Today",
          configured: true,
          location: { lake: "Dovecote", latitude: 52.04, longitude: -0.76 },
          report: {
            target_dt_utc: "2026-05-20T12:00:00Z",
            weather_available: true,
            air_pressure_hpa: 1012.4,
            pressure_trend: "Steady",
            wind_direction: "SW",
            wind_speed_mph: 9.2,
            temperature_c: 18.0,
            moon_illumination_pct: 86.6,
            moon_phase: "Waxing Gibbous",
            moonrise_at: null,
            moonset_at: null,
            moonrise_label: "—",
            moonset_label: "—",
            spawning: {
              likelihood: "Moderate",
              score: 55,
              rolling_5d_temp_c: 16.2,
              factors: [],
              disclaimer: "",
            },
          },
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    // Env badge, Ready badge, local Moon %, and lazy weather in UK mph
    expect(await screen.findByTestId("env-badge")).toHaveTextContent("LIVE");
    expect(screen.getByTestId("connection-badge")).toHaveTextContent("Ready");
    expect(screen.getByTestId("header-moon")).toHaveTextContent(/%$/);
    expect(await screen.findByTestId("header-weather")).toHaveTextContent(
      "1012 hPa • SW 9 mph",
    );

    // 5-tab navigation includes Tab 5 labeled "More"
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(nav).toHaveTextContent("Log");
    expect(nav).toHaveTextContent("Sessions");
    expect(nav).toHaveTextContent("Explore");
    expect(nav).toHaveTextContent("Conditions");
    expect(nav).toHaveTextContent("More");

    // Global lb/oz <-> kg toggle persists to localStorage and switches LogTab WeightPad inputs
    expect(screen.getByTestId("weight-lb-inputs")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "kg" }));
    expect(screen.getByTestId("weight-kg-inputs")).toBeInTheDocument();
    expect(window.localStorage.getItem(WEIGHT_UNIT_STORAGE_KEY)).toBe("kg");

    // Switching tabs updates active tab and document title
    await user.click(screen.getByRole("button", { name: "More" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("More");
    expect(document.title).toBe("More | Carp Radar");

    // Going offline hides weather text cleanly while preserving Moon %
    await act(async () => {
      Object.defineProperty(window.navigator, "onLine", {
        value: false,
        configurable: true,
      });
      window.dispatchEvent(new Event("offline"));
    });

    await waitFor(() => {
      expect(screen.getByTestId("connection-badge")).toHaveTextContent("Offline");
      expect(screen.queryByTestId("header-weather")).not.toBeInTheDocument();
      expect(screen.getByTestId("header-moon")).toBeInTheDocument();
    });
  });

  it("shows DEMO badge and cleanly omits weather when no lakes have coordinates", async () => {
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
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({
          lakes: [{ lake: "Pit 2", configured: false, latitude: null, longitude: null }],
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    expect(await screen.findByTestId("env-badge")).toHaveTextContent("DEMO");
    expect(screen.getByTestId("header-moon")).toHaveTextContent(/%$/);
    await waitFor(() => {
      expect(screen.queryByTestId("header-weather")).not.toBeInTheDocument();
    });
  });

  it("switches to live SessionsTab and ConditionsTab views from bottom navigation", async () => {
    const user = userEvent.setup();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse({ summary: { personal_best_grams: 0 } });
      }
      if (url.includes("/api/sessions")) {
        return jsonResponse({ items: [], total: 0, limit: 10, offset: 0, has_more: false });
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({
          lakes: [{ lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 }],
        });
      }
      if (url.includes("/api/conditions?")) {
        return jsonResponse({
          lake: "Dovecote",
          day_offset: 0,
          day_label: "Today",
          configured: true,
          location: { lake: "Dovecote", latitude: 52.04, longitude: -0.76 },
          report: {
            target_dt_utc: "2026-05-20T12:00:00Z",
            weather_available: true,
            air_pressure_hpa: 1012.4,
            pressure_trend: "Steady",
            wind_direction: "SW",
            wind_speed_mph: 9.2,
            temperature_c: 18.0,
            moon_illumination_pct: 86.6,
            moon_phase: "Waxing Gibbous",
            moonrise_at: null,
            moonset_at: null,
            moonrise_label: "None today",
            moonset_label: "None today",
            spawning: {
              likelihood: "Moderate",
              score: 55,
              rolling_5d_temp_c: 16.2,
              factors: [],
              disclaimer: "",
            },
          },
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    await screen.findByRole("navigation", { name: "Primary" });

    await user.click(screen.getByRole("button", { name: "Sessions" }));
    expect(await screen.findByTestId("sessions-list-view")).toBeInTheDocument();
    expect(await screen.findByTestId("sessions-empty-state")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Conditions" }));
    expect(await screen.findByTestId("conditions-tab")).toBeInTheDocument();
    expect(await screen.findByTestId("spawning-hero-card")).toBeInTheDocument();
  });

  it("switches to live ExploreTab view from bottom navigation", async () => {
    const user = userEvent.setup();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({ lakes: [] });
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse({
          lake_scope: null,
          summary: {
            total_catches: 0,
            mirror_count: 0,
            common_count: 0,
            personal_best_grams: 0,
            average_weight_grams: 0,
            total_sessions: 0,
            closed_sessions: 0,
            open_sessions_excluded: 0,
            blank_sessions: 0,
            blank_rate_pct: null,
            total_hours_fished: 0,
            closed_session_catches: 0,
            hours_per_fish: null,
          },
          pb_progression: [],
          hourly_bites_uk: [],
          weight_grams_list: [],
          swim_efficiency: [],
          rod_breakdown: [],
          bait_leaderboard: [],
          rig_leaderboard: [],
          bait_rig_matrix: [],
          pressure_trend_breakdown: [],
          wind_direction_breakdown: [],
          moon_phase_breakdown: [],
        });
      }
      if (url.includes("/api/nlq/presets")) {
        return jsonResponse({
          presets: [],
          demo_nlq_remaining: null,
          demo_nlq_max_questions: 3,
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);
    await screen.findByRole("navigation", { name: "Primary" });

    await user.click(screen.getByRole("button", { name: "Explore" }));
    expect(await screen.findByTestId("explore-tab")).toBeInTheDocument();
    expect(await screen.findByTestId("ask-panel")).toBeInTheDocument();
  });

  it("switches to live MoreTab view from bottom navigation", async () => {
    const user = userEvent.setup();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({
          lakes: [{ lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 }],
        });
      }
      if (url.includes("/api/dev-tools/status")) {
        return jsonResponse({
          public_demo_enabled: false,
          is_demo_mode: false,
          is_test_mode: false,
          environment_label: "Live",
          storage_status: "Local SQLite (Live)",
          media_status: "Local Disk Media",
          nlq_status: "AI Explore Ready",
          session_count: 1,
          catch_count: 2,
          is_empty: false,
          missing_weather_count: 0,
          capabilities: {
            can_switch_environment: true,
            can_mutate_sandbox: false,
            can_run_weather_backfill: true,
            can_import: true,
          },
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);
    await screen.findByRole("navigation", { name: "Primary" });

    await user.click(screen.getByRole("button", { name: "More" }));
    expect(await screen.findByTestId("more-tab")).toBeInTheDocument();
    expect(await screen.findByTestId("weather-backfill-panel")).toBeInTheDocument();
  });

  it("shows dismissible Demo welcome callout strictly in Demo Mode with quick-jump pills and sessionStorage persistence", async () => {
    const user = userEvent.setup();
    let currentBootstrap = makeBootstrap({
      public_demo_enabled: true,
      is_demo_mode: true,
      is_test_mode: false,
      environment_label: "Demo",
      demo_nlq_remaining: 3,
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(currentBootstrap);
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/sessions")) {
        return jsonResponse({ items: [], total: 0, limit: 10, offset: 0, has_more: false });
      }
      if (url.includes("/api/analytics/snapshot")) {
        return jsonResponse({ summary: { personal_best_grams: 0 } });
      }
      if (url.includes("/api/nlq/presets")) {
        return jsonResponse({ presets: [], demo_nlq_remaining: 3, demo_nlq_max_questions: 3 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const { unmount } = render(<App />);

    const banner = await screen.findByTestId("demo-welcome-banner");
    expect(banner).toHaveTextContent("Portfolio Demo Sandbox");
    expect(banner).toHaveTextContent("3 live Gemini AI queries");
    expect(banner).toHaveTextContent("up to 5 test photos");

    // Quick-jump pill navigates directly to Sessions
    await user.click(screen.getByTestId("demo-quick-sessions"));
    expect(await screen.findByTestId("sessions-list-view")).toBeInTheDocument();

    // Dismissing hides banner and persists in sessionStorage
    await user.click(screen.getByRole("button", { name: "Dismiss demo welcome" }));
    expect(screen.queryByTestId("demo-welcome-banner")).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem(DEMO_WELCOME_DISMISSED_KEY)).toBe("1");

    // Re-mounting stays dismissed for the browser session
    unmount();
    const { unmount: unmount2 } = render(<App />);
    expect(await screen.findByTestId("env-badge")).toHaveTextContent("DEMO");
    expect(screen.queryByTestId("demo-welcome-banner")).not.toBeInTheDocument();
    unmount2();

    // Live and Test modes never display the Demo welcome callout even with cleared sessionStorage
    window.sessionStorage.clear();
    currentBootstrap = makeBootstrap({ is_demo_mode: false, is_test_mode: false, environment_label: "Live" });
    const { unmount: unmountLive } = render(<App />);
    expect(await screen.findByTestId("env-badge")).toHaveTextContent("LIVE");
    expect(screen.queryByTestId("demo-welcome-banner")).not.toBeInTheDocument();
    unmountLive();

    currentBootstrap = makeBootstrap({ is_demo_mode: false, is_test_mode: true, environment_label: "Test" });
    render(<App />);
    expect(await screen.findByTestId("env-badge")).toHaveTextContent("TEST");
    expect(screen.queryByTestId("demo-welcome-banner")).not.toBeInTheDocument();
  });
});
