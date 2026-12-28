import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppProvider } from "../../context/AppContext";
import { PhotoLightbox, type LightboxPhotoItem } from "../PhotoLightbox";

const SAMPLE_PHOTOS: readonly LightboxPhotoItem[] = [
  {
    id: 1,
    photo_key: "live/catches/pb.webp",
    weight_grams: 17463,
    carp_type: "Mirror",
    rod: "Middle",
    caught_at: "2026-12-15T05:40",
    lake_name: "Dovecote",
    swim_name: "Motorway Swim",
    bait: "Cell Boilie",
    rig: "Ronnie Rig",
    air_pressure_hpa: 1008.2,
    pressure_trend: "Falling",
    wind_direction: "SW",
    wind_speed_mph: 12.4,
    temperature_c: 7.2,
    moon_illumination_pct: 86.6,
    moon_phase: "Waxing Gibbous",
    description: "Fully scaled mirror",
    notes: "Tight to far margin",
  },
  {
    id: 2,
    photo_key: "live/catches/common.webp",
    weight_grams: 12701,
    carp_type: "Common",
    rod: "Left",
    caught_at: "2026-12-14T23:15",
    lake_name: "Dovecote",
    swim_name: "Motorway Swim",
    bait: "Pink Wafter",
    rig: "Blowback",
    air_pressure_hpa: 1011.0,
    pressure_trend: "Steady",
    wind_direction: "W",
    wind_speed_mph: 9.0,
    temperature_c: 8.0,
    moon_illumination_pct: 86.6,
    moon_phase: "Waxing Gibbous",
    description: "",
    notes: "Night catch under headtorch",
  },
];

function renderWithProvider(ui: React.ReactElement) {
  return render(<AppProvider>{ui}</AppProvider>);
}

describe("PhotoLightbox", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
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
          tackle: { lakes: [], swims_by_lake: {}, baits: [], rigs: [] },
          demo_nlq_remaining: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("navigates photos with buttons, thumbnails, and arrow keys while gating PB strictly to all-time PB", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    renderWithProvider(
      <PhotoLightbox
        open
        onClose={onClose}
        photos={SAMPLE_PHOTOS}
        initialIndex={0}
        allTimePbGrams={17463}
      />,
    );

    expect(screen.getByTestId("lightbox-counter")).toHaveTextContent("1 / 2");
    expect(screen.getByTestId("lightbox-weight")).toHaveTextContent("38 lb 8 oz");
    expect(screen.getByTestId("lightbox-pb-badge")).toBeInTheDocument();
    expect(screen.getByText("SW 12 mph • 7°C")).toBeInTheDocument();
    expect(screen.getByText("Fully scaled mirror — Tight to far margin")).toBeInTheDocument();

    // Switch inline unit to kg
    await user.click(screen.getByRole("button", { name: "kg" }));
    expect(screen.getByTestId("lightbox-weight")).toHaveTextContent("17.46 kg");

    // Step to second photo (NOT all-time PB)
    await user.click(screen.getByRole("button", { name: "Next catch photo" }));
    expect(screen.getByTestId("lightbox-counter")).toHaveTextContent("2 / 2");
    expect(screen.getByTestId("lightbox-weight")).toHaveTextContent("12.70 kg");
    expect(screen.queryByTestId("lightbox-pb-badge")).not.toBeInTheDocument();
    expect(screen.getByText("W 9 mph • 8°C")).toBeInTheDocument();

    // ArrowLeft navigates back to first photo
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(screen.getByTestId("lightbox-counter")).toHaveTextContent("1 / 2");

    // Thumbnail jump to photo 2
    await user.click(screen.getByRole("button", { name: "View photo 2: Common" }));
    expect(screen.getByTestId("lightbox-counter")).toHaveTextContent("2 / 2");

    // Close via button
    await user.click(screen.getByRole("button", { name: "Close photo lightbox" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("omits navigation controls for a single photo and handles broken image gracefully", () => {
    renderWithProvider(
      <PhotoLightbox
        open
        onClose={vi.fn()}
        photos={[SAMPLE_PHOTOS[1]!]}
        initialIndex={0}
        allTimePbGrams={20000}
      />,
    );

    expect(screen.getByTestId("lightbox-counter")).toHaveTextContent("1 / 1");
    expect(screen.queryByRole("button", { name: "Next catch photo" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Catch photo thumbnails" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("lightbox-pb-badge")).not.toBeInTheDocument();

    const img = screen.getByRole("img", { name: /Common carp at Dovecote/i });
    fireEvent.error(img);
    expect(
      screen.getByText("Photo unavailable right now (reconnect to load private image)."),
    ).toBeInTheDocument();
  });
});
