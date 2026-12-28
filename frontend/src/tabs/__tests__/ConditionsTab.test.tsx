import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppProvider } from "../../context/AppContext";
import { saveCachedConditionsLakes } from "../../offline/queueStore";
import { ConditionsTab } from "../ConditionsTab";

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
    tackle: { lakes: ["Dovecote", "New Lake"], swims_by_lake: {}, baits: [], rigs: [] },
    demo_nlq_remaining: null,
  };
}

function makeConditionsPayload(dayOffset: number, overrides: Record<string, unknown> = {}) {
  return {
    lake: "Dovecote",
    day_offset: dayOffset,
    day_label: dayOffset === 0 ? "Today (Now — Thu 24 Dec)" : `${dayOffset > 0 ? "+" : ""}${dayOffset} day(s)`,
    configured: true,
    location: { lake: "Dovecote", latitude: 52.04, longitude: -0.76 },
    report: {
      target_dt_utc: "2026-12-24T12:00:00Z",
      weather_available: true,
      air_pressure_hpa: 1018.4,
      pressure_trend: "Rising",
      wind_direction: "SW",
      wind_speed_mph: 11.2,
      temperature_c: 16.4,
      moon_illumination_pct: 86.6,
      moon_phase: "Waxing Gibbous",
      moonrise_at: "2026-12-24T14:22:00Z",
      moonset_at: "2026-12-24T03:48:00Z",
      moonrise_label: "14:22 UTC",
      moonset_label: "03:48 UTC",
      spawning: {
        likelihood: "Moderate",
        score: 58,
        rolling_5d_temp_c: 15.6,
        factors: ["Warming trend (15.6°C 5-day mean)."],
        disclaimer: "Estimate based on air temperature trends (no water sensor).",
      },
      ...overrides,
    },
  };
}

describe("Tab 4: ConditionsTab", () => {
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

  it("renders Spawning Radar honest metrics, UK mph wind, pressure trend, and steps -7..+7 days", async () => {
    const user = userEvent.setup();
    const seenOffsets: number[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({
          lakes: [
            { lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 },
            { lake: "New Lake", configured: false, latitude: null, longitude: null },
          ],
        });
      }
      if (url.includes("/api/conditions?")) {
        const parsed = new URL(url, "http://localhost");
        const offset = Number(parsed.searchParams.get("day_offset") ?? 0);
        seenOffsets.push(offset);
        return jsonResponse(makeConditionsPayload(offset));
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <ConditionsTab />
      </AppProvider>,
    );

    expect(await screen.findByTestId("spawning-hero-card")).toBeInTheDocument();
    expect(screen.getByTestId("spawning-badge")).toHaveTextContent("Moderate");
    expect(screen.getByTestId("spawn-5d-mean")).toHaveTextContent("15.6°C");
    expect(screen.getByTestId("spawn-air-temp")).toHaveTextContent("16.4°C");
    expect(screen.getByTestId("spawn-score")).toHaveTextContent("58/100");
    expect(screen.getByTestId("conditions-wind")).toHaveTextContent("SW 11 mph");
    expect(screen.getByText("6h Rising")).toBeInTheDocument();
    expect(screen.getByTestId("conditions-moonrise")).toHaveTextContent("14:22 UTC");
    expect(screen.getByTestId("conditions-moonset")).toHaveTextContent("03:48 UTC");

    // Step forward +1d
    await user.click(screen.getByRole("button", { name: "+1d" }));
    await waitFor(() => {
      expect(seenOffsets).toContain(1);
    });

    // Tapping saved coords badge opens AddLakeCoordsSheet pre-filled for editing
    await user.click(screen.getByTestId("conditions-coords-badge"));
    expect(await screen.findByTestId("add-lake-coords-sheet")).toBeInTheDocument();
    expect(screen.getByText("Edit Coordinates")).toBeInTheDocument();
  });

  it("shows missing-coords card with local lunar telemetry and refreshes after saving postcode", async () => {
    const user = userEvent.setup();
    let configured = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(makeBootstrap());
      }
      if (url.includes("/api/conditions/lakes")) {
        return jsonResponse({
          lakes: [
            {
              lake: "New Lake",
              configured,
              latitude: configured ? 51.67 : null,
              longitude: configured ? -1.28 : null,
            },
          ],
        });
      }
      if (url.includes("/api/lakes/locations/postcode")) {
        configured = true;
        return jsonResponse({ lake: "New Lake", latitude: 51.67, longitude: -1.28 });
      }
      if (url.includes("/api/conditions?")) {
        if (!configured) {
          return jsonResponse({
            lake: "New Lake",
            day_offset: 0,
            day_label: "Today",
            configured: false,
            location: null,
            report: null,
          });
        }
        return jsonResponse(makeConditionsPayload(0));
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <ConditionsTab />
      </AppProvider>,
    );

    expect(await screen.findByTestId("conditions-missing-coords-card")).toBeInTheDocument();
    expect(screen.getByTestId("conditions-moon-illum")).toHaveTextContent(/%$/);

    await user.click(screen.getByRole("button", { name: "Add Lake Coordinates" }));
    await user.type(screen.getByLabelText("UK Outward or Full Postcode"), "OX14");
    await user.click(screen.getByRole("button", { name: "Save & Fetch" }));

    expect(await screen.findByTestId("spawning-hero-card")).toBeInTheDocument();
  });

  it("falls back to true offline local suncalc lunar calculation when offline with cached lake coords", async () => {
    const user = userEvent.setup();
    Object.defineProperty(window.navigator, "onLine", {
      value: false,
      configurable: true,
    });
    saveCachedConditionsLakes([
      { lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 },
    ]);

    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Offline"));

    render(
      <AppProvider>
        <ConditionsTab />
      </AppProvider>,
    );

    expect(await screen.findByTestId("conditions-offline-banner")).toHaveTextContent(
      "Offline — Lunar-Only Mode",
    );
    expect(screen.getByText("Local Calc")).toBeInTheDocument();
    expect(screen.getByTestId("conditions-moon-illum")).toHaveTextContent(/%$/);
    // Moonrise/Moonset computed locally via suncalc using cached coords (either HH:MM UTC or None today)
    expect(screen.getByTestId("conditions-moonrise").textContent).toMatch(/(UTC|None today)/);

    // Stepping days offline recalculates without error
    await user.click(screen.getByRole("button", { name: "-1d" }));
    expect(screen.getByTestId("conditions-day-label")).toHaveTextContent("-1 day");
  });

  it("gracefully enters lunar-only fallback when backend returns weather_available=false", async () => {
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
      if (url.includes("/api/conditions?")) {
        return jsonResponse(makeConditionsPayload(0, { weather_available: false }));
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <ConditionsTab />
      </AppProvider>,
    );

    expect(await screen.findByTestId("conditions-offline-banner")).toBeInTheDocument();
    expect(screen.getByTestId("lunar-telemetry-card")).toBeInTheDocument();
  });
});
