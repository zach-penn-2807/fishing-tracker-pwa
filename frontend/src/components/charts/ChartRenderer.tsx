import type {
  BaitRigCellDTO,
  CategoryStatDTO,
  HourlyBiteBucketDTO,
  PBPointDTO,
} from "../../api/client";
import { formatWeight, type WeightUnit } from "../../utils/formatting";
import { SonarHorizontalBars } from "./SonarHorizontalBars";
import { SonarLineChart } from "./SonarLineChart";
import { SonarMatrixGrid } from "./SonarMatrixGrid";
import {
  SonarVerticalBars,
  buildWeightHistogramBins,
  type VerticalBarItem,
} from "./SonarVerticalBars";

export type ChartKind =
  | "pb_progression"
  | "hourly_bites"
  | "weight_distribution"
  | "swim_efficiency"
  | "rod_breakdown"
  | "bait_leaderboard"
  | "rig_leaderboard"
  | "bait_rig_heatmap"
  | "pressure_trend"
  | "wind_direction"
  | "moon_phase";

export interface ChartRendererProps {
  readonly chartKind: string | null | undefined;
  readonly chartData: Record<string, unknown> | null | undefined;
  readonly weightUnit: WeightUnit;
  readonly titleOverride?: string;
}

const SHORT_MOON_LABELS: Readonly<Record<string, string>> = {
  "new moon": "New",
  "waxing crescent": "Wax Cr",
  "first quarter": "1st Qtr",
  "waxing gibbous": "Wax Gb",
  "full moon": "Full",
  "waning gibbous": "Wan Gb",
  "last quarter": "Lst Qtr",
  "waning crescent": "Wan Cr",
  unspecified: "Other",
};

function shortenMoonPhase(label: string): string {
  return SHORT_MOON_LABELS[label.trim().toLowerCase()] ?? label.slice(0, 6);
}

function getPressureBarColor(label: string, isPeak: boolean): string {
  const lower = label.trim().toLowerCase();
  if (lower === "rising") return "bg-success";
  if (lower === "falling") return "bg-offline";
  if (lower === "steady") return isPeak ? "bg-primary" : "bg-secondary";
  return "bg-outline";
}

function formatCategoryDetail(item: CategoryStatDTO, weightUnit: WeightUnit): string {
  const parts = [
    `${item.label} • ${item.catches} ${item.catches === 1 ? "catch" : "catches"} (${item.mirrors}M/${item.commons}C)`,
  ];
  if (item.max_grams > 0) {
    parts.push(`PB ${formatWeight(item.max_grams, weightUnit, false)}`);
  }
  if (item.avg_grams > 0) {
    parts.push(`Avg ${formatWeight(item.avg_grams, weightUnit, false)}`);
  }
  return parts.join(" • ");
}

function categoryItemsToVertical(
  items: readonly CategoryStatDTO[],
  weightUnit: WeightUnit,
  options?: {
    readonly colorFor?: (item: CategoryStatDTO, isPeak: boolean) => string;
    readonly shortLabelFor?: (label: string) => string;
  },
): VerticalBarItem[] {
  const peakCount = items.reduce((acc, item) => Math.max(acc, item.catches), 0);
  return items.map((item) => {
    const isPeak = peakCount > 0 && item.catches === peakCount;
    return {
      id: item.label,
      label: item.label,
      shortLabel: options?.shortLabelFor ? options.shortLabelFor(item.label) : item.label,
      count: item.catches,
      isPeak,
      barColorClass: options?.colorFor ? options.colorFor(item, isPeak) : undefined,
      detail: formatCategoryDetail(item, weightUnit),
    };
  });
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

/**
 * Single typed Emerald Sonar chart router covering all 11 backend chart_kind payloads.
 */
export function ChartRenderer({
  chartKind,
  chartData,
  weightUnit,
  titleOverride,
}: ChartRendererProps) {
  if (!chartKind || !chartData) {
    return null;
  }

  switch (chartKind as ChartKind) {
    case "pb_progression": {
      const points = asArray<PBPointDTO>(chartData.points);
      return (
        <SonarLineChart
          testId="chart-pb-progression"
          title={titleOverride ?? "Personal Best Progression"}
          points={points}
          weightUnit={weightUnit}
        />
      );
    }

    case "hourly_bites": {
      const buckets = asArray<HourlyBiteBucketDTO>(chartData.buckets);
      const peakCount = buckets.reduce((acc, b) => Math.max(acc, b.catches), 0);
      const peakBucket = buckets.find((b) => peakCount > 0 && b.catches === peakCount);
      const items: VerticalBarItem[] = buckets.map((b) => {
        const hh = String(b.hour).padStart(2, "0");
        const isPeak = peakCount > 0 && b.catches === peakCount;
        return {
          id: `hour_${b.hour}`,
          label: `${hh}:00`,
          shortLabel: hh,
          count: b.catches,
          isPeak,
          detail: `${hh}:00–${hh}:59 UK • ${b.catches} ${b.catches === 1 ? "catch" : "catches"}`,
        };
      });
      const subtitle = peakBucket
        ? `Peak ${String(peakBucket.hour).padStart(2, "0")}:00 (${peakBucket.catches})`
        : "UK local time";
      return (
        <SonarVerticalBars
          testId="chart-hourly-bites"
          title={titleOverride ?? "24-Hour Bite Window (UK)"}
          subtitle={subtitle}
          items={items}
          compactTicks
          emptyMessage="No timestamped catches available for bite-window analysis."
        />
      );
    }

    case "weight_distribution": {
      const weights = asArray<number>(chartData.weights_grams);
      const bins = buildWeightHistogramBins(weights, weightUnit);
      return (
        <SonarVerticalBars
          testId="chart-weight-distribution"
          title={titleOverride ?? "Weight Distribution"}
          subtitle={weightUnit === "kg" ? "kg bands" : "lb bands"}
          items={bins}
          emptyMessage="No catch weights logged yet."
        />
      );
    }

    case "swim_efficiency": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarHorizontalBars
          testId="chart-swim-efficiency"
          title={titleOverride ?? "Swim Efficiency"}
          subtitle="Catches & h/fish"
          items={items}
          weightUnit={weightUnit}
          showEffortBadge
          barColorClass="bg-primary"
          emptyMessage="No swims recorded in this scope yet."
        />
      );
    }

    case "rod_breakdown": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarVerticalBars
          testId="chart-rod-breakdown"
          title={titleOverride ?? "Rod Distribution"}
          subtitle="L / M / R"
          items={categoryItemsToVertical(items, weightUnit, {
            colorFor: (_, isPeak) => (isPeak ? "bg-primary" : "bg-secondary"),
          })}
          emptyMessage="No catches recorded by rod yet."
        />
      );
    }

    case "bait_leaderboard": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarHorizontalBars
          testId="chart-bait-leaderboard"
          title={titleOverride ?? "Top Baits"}
          subtitle="Ranked"
          items={items}
          weightUnit={weightUnit}
          barColorClass="bg-primary"
          emptyMessage="No baits recorded yet."
        />
      );
    }

    case "rig_leaderboard": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarHorizontalBars
          testId="chart-rig-leaderboard"
          title={titleOverride ?? "Top Rigs"}
          subtitle="Ranked"
          items={items}
          weightUnit={weightUnit}
          barColorClass="bg-secondary"
          emptyMessage="No rigs recorded yet."
        />
      );
    }

    case "bait_rig_heatmap": {
      const cells = asArray<BaitRigCellDTO>(chartData.cells);
      return (
        <SonarMatrixGrid
          testId="chart-bait-rig-heatmap"
          title={titleOverride ?? "Bait × Rig Matrix"}
          cells={cells}
          weightUnit={weightUnit}
        />
      );
    }

    case "pressure_trend": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarVerticalBars
          testId="chart-pressure-trend"
          title={titleOverride ?? "Barometric Pressure Trend"}
          subtitle="6h delta"
          items={categoryItemsToVertical(items, weightUnit, {
            colorFor: (item, isPeak) => getPressureBarColor(item.label, isPeak),
          })}
          emptyMessage="No barometric pressure data recorded yet."
        />
      );
    }

    case "wind_direction": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarVerticalBars
          testId="chart-wind-direction"
          title={titleOverride ?? "Wind Direction"}
          subtitle="Compass"
          items={categoryItemsToVertical(items, weightUnit, {
            colorFor: (_, isPeak) => (isPeak ? "bg-primary" : "bg-secondary"),
          })}
          emptyMessage="No wind direction data recorded yet."
        />
      );
    }

    case "moon_phase": {
      const items = asArray<CategoryStatDTO>(chartData.items);
      return (
        <SonarVerticalBars
          testId="chart-moon-phase"
          title={titleOverride ?? "Moon Phase Breakdown"}
          subtitle="Lunar cycle"
          items={categoryItemsToVertical(items, weightUnit, {
            colorFor: (_, isPeak) => (isPeak ? "bg-warning" : "bg-primary/75"),
            shortLabelFor: shortenMoonPhase,
          })}
          emptyMessage="No moon phase data recorded yet."
        />
      );
    }

    default:
      return null;
  }
}
