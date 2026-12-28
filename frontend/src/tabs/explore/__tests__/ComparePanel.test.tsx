import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BootstrapResponse, ComparisonResponseDTO } from "../../../api/client";
import { AppProvider } from "../../../context/AppContext";
import { ComparePanel } from "../ComparePanel";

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
        Dovecote: ["Motorway Swim", "The Point"],
        "Pit 2": ["Island", "Reeds"],
      },
      baits: ["Krill Wafter", "Pink Pop-Up"],
      rigs: ["Ronnie Rig"],
    },
    demo_nlq_remaining: null,
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeLakeCompare(valA: string, valB: string): ComparisonResponseDTO {
  return {
    mode: "lake",
    lake_scope: null,
    side_a: {
      label: `Lake A: ${valA}`,
      value: valA,
      total: valA === "Dovecote" ? 12 : 5,
      mirrors: valA === "Dovecote" ? 8 : 2,
      commons: valA === "Dovecote" ? 4 : 3,
      max_grams: valA === "Dovecote" ? 17463 : 13608,
      avg_grams: valA === "Dovecote" ? 11000 : 9000,
      rods: {
        Left: { total: 4, mirrors: 2, commons: 2 },
        Middle: { total: 5, mirrors: 4, commons: 1 },
        Right: { total: 3, mirrors: 2, commons: 1 },
      },
      effort_safe: true,
      closed_sessions: valA === "Dovecote" ? 6 : 3,
      blank_rate_pct: valA === "Dovecote" ? 16.7 : 33.3,
      hours_fished: valA === "Dovecote" ? 96.0 : 48.0,
      hours_per_fish: valA === "Dovecote" ? 8.0 : 9.6,
    },
    side_b: {
      label: `Lake B: ${valB}`,
      value: valB,
      total: valB === "Dovecote" ? 12 : 5,
      mirrors: valB === "Dovecote" ? 8 : 2,
      commons: valB === "Dovecote" ? 4 : 3,
      max_grams: valB === "Dovecote" ? 17463 : 13608,
      avg_grams: valB === "Dovecote" ? 11000 : 9000,
      rods: {
        Left: { total: 2, mirrors: 1, commons: 1 },
        Middle: { total: 2, mirrors: 1, commons: 1 },
        Right: { total: 1, mirrors: 0, commons: 1 },
      },
      effort_safe: true,
      closed_sessions: valB === "Dovecote" ? 6 : 3,
      blank_rate_pct: valB === "Dovecote" ? 16.7 : 33.3,
      hours_fished: valB === "Dovecote" ? 96.0 : 48.0,
      hours_per_fish: valB === "Dovecote" ? 8.0 : 9.6,
    },
  };
}

describe("ComparePanel", () => {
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

  it("renders all lake effort rows, supports Swap, guards Same Group without fetching, and handles one-tap alternative", async () => {
    const user = userEvent.setup();
    const compareUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/analytics/compare")) {
        compareUrls.push(url);
        const parsed = new URL(url, "http://localhost");
        return jsonResponse(
          makeLakeCompare(
            parsed.searchParams.get("value_a") ?? "Dovecote",
            parsed.searchParams.get("value_b") ?? "Pit 2",
          ),
        );
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <ComparePanel onSwitchToStats={() => {}} />
      </AppProvider>,
    );

    expect(await screen.findByTestId("compare-row-closed-sessions")).toBeInTheDocument();
    expect(screen.getByTestId("compare-row-hours-fished")).toBeInTheDocument();
    expect(screen.getByTestId("compare-row-hours-per-fish")).toBeInTheDocument();
    expect(screen.getByTestId("compare-row-blank-rate")).toBeInTheDocument();
    expect(screen.getByTestId("compare-row-pb")).toHaveTextContent("38 lb 8 oz");
    expect(screen.queryByTestId("compare-effort-note")).not.toBeInTheDocument();

    // Swap flips Group A <-> Group B
    await user.click(screen.getByRole("button", { name: "Swap" }));
    await waitFor(() => {
      expect(
        compareUrls.some((u) => {
          const params = new URL(u, "http://localhost").searchParams;
          return (
            params.get("value_a") === "Pit 2" &&
            params.get("value_b") === "Dovecote"
          );
        }),
      ).toBe(true);
    });

    // Picking same option on both sides suppresses API fetch and disables Swap
    const fetchCountBefore = compareUrls.length;
    await user.selectOptions(screen.getByLabelText("Select Group B"), "Pit 2");
    expect(await screen.findByTestId("compare-same-group")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Swap" })).toBeDisabled();
    expect(compareUrls.length).toBe(fetchCountBefore);

    // One-tap alternative button resolves warning and resumes fetching
    await user.click(screen.getByRole("button", { name: "Compare with Dovecote Instead" }));
    expect(await screen.findByTestId("compare-row-total")).toBeInTheDocument();
    expect(screen.queryByTestId("compare-same-group")).not.toBeInTheDocument();
  });

  it("enforces the Effort Math Trap across Swim (no blank rate) and Bait/Moon (no trip effort + helper note) with lake scoping", async () => {
    const user = userEvent.setup();
    const seenUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap());
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      if (url.includes("/api/analytics/compare")) {
        seenUrls.push(url);
        const parsed = new URL(url, "http://localhost");
        const mode = parsed.searchParams.get("mode") as ComparisonResponseDTO["mode"];
        const a = parsed.searchParams.get("value_a") ?? "A";
        const b = parsed.searchParams.get("value_b") ?? "B";
        if (mode === "swim") {
          return jsonResponse({
            mode: "swim",
            lake_scope: parsed.searchParams.get("lake_name"),
            side_a: {
              label: `Swim A: ${a}`,
              value: a,
              total: 4,
              mirrors: 3,
              commons: 1,
              max_grams: 15000,
              avg_grams: 10000,
              rods: {},
              effort_safe: true,
              closed_sessions: null,
              blank_rate_pct: null,
              hours_fished: 40,
              hours_per_fish: 10,
            },
            side_b: {
              label: `Swim B: ${b}`,
              value: b,
              total: 2,
              mirrors: 1,
              commons: 1,
              max_grams: 12000,
              avg_grams: 9000,
              rods: {},
              effort_safe: true,
              closed_sessions: null,
              blank_rate_pct: null,
              hours_fished: 30,
              hours_per_fish: 15,
            },
          });
        }
        return jsonResponse({
          mode,
          lake_scope: parsed.searchParams.get("lake_name"),
          side_a: {
            label: `${mode} A: ${a}`,
            value: a,
            total: 4,
            mirrors: 2,
            commons: 2,
            max_grams: 15000,
            avg_grams: 10000,
            rods: {},
            effort_safe: false,
            closed_sessions: null,
            blank_rate_pct: null,
            hours_fished: null,
            hours_per_fish: null,
          },
          side_b: {
            label: `${mode} B: ${b}`,
            value: b,
            total: 3,
            mirrors: 2,
            commons: 1,
            max_grams: 12000,
            avg_grams: 9500,
            rods: {},
            effort_safe: false,
            closed_sessions: null,
            blank_rate_pct: null,
            hours_fished: null,
            hours_per_fish: null,
          },
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <AppProvider>
        <ComparePanel onSwitchToStats={() => {}} />
      </AppProvider>,
    );

    // Switch to Swim -> lake scope selector appears, blank rate hidden, hours/fish shown
    await user.click(await screen.findByRole("tab", { name: "Swim" }));
    expect(await screen.findByTestId("compare-row-hours-per-fish")).toBeInTheDocument();
    expect(screen.queryByTestId("compare-row-blank-rate")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compare-row-closed-sessions")).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Comparison lake scope"), "Dovecote");
    await waitFor(() => {
      expect(seenUrls.some((u) => u.includes("mode=swim") && u.includes("lake_name=Dovecote"))).toBe(true);
    });

    // Switch to Bait -> all trip effort rows hidden + helper note displayed
    await user.click(screen.getByRole("tab", { name: "Bait" }));
    expect(await screen.findByTestId("compare-effort-note")).toBeInTheDocument();
    expect(screen.queryByTestId("compare-row-hours-per-fish")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compare-row-hours-fished")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compare-row-blank-rate")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compare-row-closed-sessions")).not.toBeInTheDocument();

    // Switch to Moon -> still strictly catch-only
    await user.click(screen.getByRole("tab", { name: "Moon" }));
    expect(await screen.findByTestId("compare-effort-note")).toBeInTheDocument();
    expect(seenUrls.some((u) => u.includes("mode=moon"))).toBe(true);
  });

  it("shows insufficient options card for <2 lakes and amber offline fallback with View Stats Offline CTA", async () => {
    const user = userEvent.setup();
    const onSwitchToStats = vi.fn();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) {
        return jsonResponse(
          makeBootstrap({
            tackle: { lakes: ["Dovecote"], swims_by_lake: {}, baits: [], rigs: [] },
          }),
        );
      }
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/offline/context")) return jsonResponse({ enabled: false });
      return jsonResponse({ detail: "Not found" }, 404);
    });

    const { rerender } = render(
      <AppProvider>
        <ComparePanel onSwitchToStats={onSwitchToStats} />
      </AppProvider>,
    );

    expect(await screen.findByTestId("compare-insufficient-options")).toBeInTheDocument();

    // Now test offline state
    await act(async () => {
      Object.defineProperty(window.navigator, "onLine", {
        value: false,
        configurable: true,
      });
      window.dispatchEvent(new Event("offline"));
    });
    rerender(
      <AppProvider>
        <ComparePanel onSwitchToStats={onSwitchToStats} />
      </AppProvider>,
    );

    expect(await screen.findByTestId("compare-offline-state")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View Stats Offline" }));
    expect(onSwitchToStats).toHaveBeenCalledTimes(1);
  });
});
