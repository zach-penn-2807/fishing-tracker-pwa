import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ChartRenderer } from "../ChartRenderer";
import { SonarLineChart } from "../SonarLineChart";
import { SonarSplitBar } from "../SonarSplitBar";

describe("Emerald Sonar Chart Library", () => {
  it("renders all 11 backend chart_kind payloads cleanly and supports touch tap-to-inspect readouts", async () => {
    const user = userEvent.setup();

    const categoryItems = [
      {
        label: "Motorway Swim",
        catches: 6,
        mirrors: 4,
        commons: 2,
        max_grams: 17463,
        avg_grams: 12000,
        hours_fished: 36,
        hours_per_fish: 6.0,
      },
      {
        label: "Point",
        catches: 3,
        mirrors: 2,
        commons: 1,
        max_grams: 13000,
        avg_grams: 10500,
        hours_fished: 24,
        hours_per_fish: 8.0,
      },
    ];

    const hourlyBuckets = Array.from({ length: 24 }, (_, hour) => ({
      hour,
      catches: hour === 4 ? 5 : hour === 22 ? 2 : 0,
    }));

    const { rerender } = render(
      <ChartRenderer
        chartKind="pb_progression"
        chartData={{
          points: [
            {
              caught_at: "2026-04-01T08:00",
              weight_grams: 11340,
              carp_type: "Mirror",
              lake_name: "Pit 2",
              swim_name: "Reeds",
            },
            {
              caught_at: "2026-05-12T04:15",
              weight_grams: 17463,
              carp_type: "Common",
              lake_name: "Dovecote",
              swim_name: "Motorway Swim",
            },
          ],
        }}
        weightUnit="lb"
      />,
    );

    expect(screen.getByTestId("chart-pb-progression-readout")).toHaveTextContent("38 lb 8 oz");
    await user.click(screen.getByRole("button", { name: /#1 25 lb 0 oz/i }));
    expect(screen.getByTestId("chart-pb-progression-readout")).toHaveTextContent("Pit 2 — Reeds");

    // 2. hourly_bites
    rerender(
      <ChartRenderer
        chartKind="hourly_bites"
        chartData={{ buckets: hourlyBuckets }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-hourly-bites-readout")).toHaveTextContent(
      "04:00–04:59 UK • 5 catches",
    );
    await user.click(screen.getByRole("button", { name: "22:00: 2 catches" }));
    expect(screen.getByTestId("chart-hourly-bites-readout")).toHaveTextContent(
      "22:00–22:59 UK • 2 catches",
    );

    // 3. weight_distribution
    rerender(
      <ChartRenderer
        chartKind="weight_distribution"
        chartData={{ weights_grams: [8000, 10500, 14000, 17463] }}
        weightUnit="kg"
      />,
    );
    expect(screen.getByTestId("chart-weight-distribution")).toHaveTextContent("kg bands");

    // 4. swim_efficiency (with Option B h/fish badge)
    rerender(
      <ChartRenderer
        chartKind="swim_efficiency"
        chartData={{ items: categoryItems }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-swim-efficiency")).toHaveTextContent("6.0 h/fish");
    await user.click(screen.getByRole("button", { name: /Point/i }));
    expect(screen.getByTestId("chart-swim-efficiency-readout")).toHaveTextContent(
      "Closed effort: 24.0h • 8.0 h/fish",
    );

    // 5. rod_breakdown
    rerender(
      <ChartRenderer
        chartKind="rod_breakdown"
        chartData={{ items: [{ ...categoryItems[0]!, label: "Left" }] }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-rod-breakdown")).toHaveTextContent("Rod Distribution");

    // 6. bait_leaderboard
    rerender(
      <ChartRenderer
        chartKind="bait_leaderboard"
        chartData={{ items: [{ ...categoryItems[0]!, label: "Krill Wafter" }] }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-bait-leaderboard")).toHaveTextContent("Krill Wafter");

    // 7. rig_leaderboard
    rerender(
      <ChartRenderer
        chartKind="rig_leaderboard"
        chartData={{ items: [{ ...categoryItems[0]!, label: "Ronnie Rig" }] }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-rig-leaderboard")).toHaveTextContent("Ronnie Rig");

    // 8. bait_rig_heatmap
    rerender(
      <ChartRenderer
        chartKind="bait_rig_heatmap"
        chartData={{
          cells: [
            { bait: "Krill", rig: "Ronnie", catches: 4, max_grams: 17463, avg_grams: 12000 },
            { bait: "Cell", rig: "Chod", catches: 2, max_grams: 11000, avg_grams: 10000 },
          ],
        }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-bait-rig-heatmap-readout")).toHaveTextContent(
      "Krill + Ronnie",
    );
    await user.click(screen.getByRole("button", { name: "Cell + Chod: 2 catches" }));
    expect(screen.getByTestId("chart-bait-rig-heatmap-readout")).toHaveTextContent("Cell + Chod");

    // 9. pressure_trend
    rerender(
      <ChartRenderer
        chartKind="pressure_trend"
        chartData={{
          items: [
            { ...categoryItems[0]!, label: "Falling" },
            { ...categoryItems[1]!, label: "Rising" },
          ],
        }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-pressure-trend")).toHaveTextContent("Barometric Pressure Trend");

    // 10. wind_direction
    rerender(
      <ChartRenderer
        chartKind="wind_direction"
        chartData={{ items: [{ ...categoryItems[0]!, label: "SW" }] }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-wind-direction")).toHaveTextContent("Wind Direction");

    // 11. moon_phase
    rerender(
      <ChartRenderer
        chartKind="moon_phase"
        chartData={{ items: [{ ...categoryItems[0]!, label: "Full Moon" }] }}
        weightUnit="lb"
      />,
    );
    expect(screen.getByTestId("chart-moon-phase")).toHaveTextContent("Moon Phase Breakdown");
    expect(screen.getByTestId("chart-moon-phase-readout")).toHaveTextContent("Full Moon");

    // Unknown kind returns null safely
    rerender(<ChartRenderer chartKind="unknown_kind" chartData={{}} weightUnit="lb" />);
    expect(screen.queryByTestId("chart-moon-phase")).not.toBeInTheDocument();
  });

  it("handles single-point PB progression and empty datasets cleanly without NaN", () => {
    const { container, rerender } = render(
      <SonarLineChart
        points={[
          {
            caught_at: "2026-06-01T10:00",
            weight_grams: 13608,
            carp_type: "Mirror",
            lake_name: "Dovecote",
            swim_name: "Point",
          },
        ]}
        weightUnit="lb"
      />,
    );
    expect(container.innerHTML).not.toContain("NaN");
    expect(screen.getByText("30 lb 0 oz")).toBeInTheDocument();

    rerender(<SonarLineChart points={[]} weightUnit="lb" />);
    expect(
      screen.getByText("Log catches to track your Personal Best progression."),
    ).toBeInTheDocument();
  });

  it("computes SonarSplitBar species ratio and size bands in both lb and kg units", () => {
    const weights = [8000, 9072, 13599, 13608, 17463]; // <20lb:1, 20-29:2, 30+:2 | <9kg:1, 9-13.5:2, 13.6+:2
    const { rerender } = render(
      <SonarSplitBar
        mirrorCount={3}
        commonCount={2}
        weightGramsList={weights}
        weightUnit="lb"
      />,
    );

    expect(screen.getByText("3 Mirror • 2 Common")).toBeInTheDocument();
    expect(screen.getByText("<20 lb")).toBeInTheDocument();
    expect(screen.getByText("30 lb+")).toBeInTheDocument();
    expect(screen.getByTestId("split-band-small")).toHaveTextContent("1");
    expect(screen.getByTestId("split-band-mid")).toHaveTextContent("2");
    expect(screen.getByTestId("split-band-big")).toHaveTextContent("2");

    rerender(
      <SonarSplitBar
        mirrorCount={3}
        commonCount={2}
        weightGramsList={weights}
        weightUnit="kg"
      />,
    );
    expect(screen.getByText("<9 kg")).toBeInTheDocument();
    expect(screen.getByText("13.6 kg+")).toBeInTheDocument();
    expect(screen.getByTestId("split-band-big")).toHaveTextContent("2");
  });
});
