import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppProvider } from "../../context/AppContext";
import { AddLakeCoordsSheet } from "../AddLakeCoordsSheet";

function makeBootstrapResponse() {
  return new Response(
    JSON.stringify({
      public_demo_enabled: false,
      require_owner_auth: false,
      is_locked: false,
      is_demo_mode: false,
      is_test_mode: false,
      owner_unlock_configured: true,
      environment_label: "Live",
      status: { storage: "Local", media: "Local", nlq: "Ready" },
      active_session: null,
      tackle: { lakes: ["Dovecote"], swims_by_lake: {}, baits: [], rigs: [] },
      demo_nlq_remaining: null,
    }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

describe("AddLakeCoordsSheet", () => {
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

  it("saves UK postcode via PUT /api/lakes/locations/postcode and surfaces 503 outage errors", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    const onClose = vi.fn();
    let shouldFail = true;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return makeBootstrapResponse();
      }
      if (url.includes("/api/lakes/locations/postcode")) {
        if (shouldFail) {
          return new Response(
            JSON.stringify({ detail: "Postcode lookup service is unavailable." }),
            { status: 503, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(
          JSON.stringify({ lake: "Dovecote", latitude: 52.02, longitude: -0.71 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ lakes: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <AppProvider>
        <AddLakeCoordsSheet
          open
          onClose={onClose}
          initialLakeName="Dovecote"
          onSaved={onSaved}
        />
      </AppProvider>,
    );

    const postcodeInput = screen.getByLabelText("UK Outward or Full Postcode");
    await user.type(postcodeInput, "MK7");
    await user.click(screen.getByRole("button", { name: "Save & Fetch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Postcode lookup service is unavailable.",
    );
    expect(onSaved).not.toHaveBeenCalled();

    shouldFail = false;
    await user.click(screen.getByRole("button", { name: "Save & Fetch" }));

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith({
        lake: "Dovecote",
        latitude: 52.02,
        longitude: -0.71,
      });
      expect(onClose).toHaveBeenCalledTimes(1);
    });
  });

  it("validates manual lat/lon range, shows rounded ~1 km preview, and submits PUT /api/lakes/locations/manual", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return makeBootstrapResponse();
      }
      if (url.includes("/api/lakes/locations/manual")) {
        const req = input as Request;
        const body = (await req.clone().json()) as {
          lake: string;
          latitude: number;
          longitude: number;
        };
        return new Response(
          JSON.stringify({
            lake: body.lake,
            latitude: Math.round(body.latitude * 100) / 100,
            longitude: Math.round(body.longitude * 100) / 100,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ lakes: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <AppProvider>
        <AddLakeCoordsSheet
          open
          onClose={vi.fn()}
          initialLakeName="Pit 2"
          initialLatitude={51.674}
          initialLongitude={-1.283}
          onSaved={onSaved}
        />
      </AppProvider>,
    );

    // Pre-filled existing coords default straight to Lat / Lon tab
    expect(screen.getByTestId("coords-preview")).toHaveTextContent(
      "51.67° N, 1.28° W • ~1 km",
    );

    const latInput = screen.getByLabelText("Latitude");
    await user.clear(latInput);
    await user.type(latInput, "99");
    await user.click(screen.getByRole("button", { name: "Save & Fetch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Latitude must be -90 to 90 and longitude must be -180 to 180.",
    );

    await user.clear(latInput);
    await user.type(latInput, "52.044");
    expect(screen.getByTestId("coords-preview")).toHaveTextContent(
      "52.04° N, 1.28° W • ~1 km",
    );

    await user.click(screen.getByRole("button", { name: "Save & Fetch" }));
    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith({
        lake: "Pit 2",
        latitude: 52.04,
        longitude: -1.28,
      });
    });
  });

  it("disables saving cleanly when offline", () => {
    Object.defineProperty(window.navigator, "onLine", {
      value: false,
      configurable: true,
    });
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Offline"));

    render(
      <AppProvider>
        <AddLakeCoordsSheet
          open
          onClose={vi.fn()}
          initialLakeName="Dovecote"
          onSaved={vi.fn()}
        />
      </AppProvider>,
    );

    expect(screen.getByRole("status")).toHaveTextContent("Offline — reconnect");
    expect(screen.getByRole("button", { name: "Save & Fetch" })).toBeDisabled();
  });
});
