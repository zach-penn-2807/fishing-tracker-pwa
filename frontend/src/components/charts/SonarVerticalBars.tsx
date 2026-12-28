import { useEffect, useMemo, useState } from "react";
import {
  GRAMS_PER_OZ,
  OZ_PER_LB,
  gramsToKg,
  type WeightUnit,
} from "../../utils/formatting";

export interface VerticalBarItem {
  readonly id: string;
  readonly label: string;
  readonly shortLabel?: string;
  readonly count: number;
  readonly detail: string;
  readonly isPeak?: boolean;
  readonly barColorClass?: string;
}

export interface SonarVerticalBarsProps {
  readonly title: string;
  readonly subtitle?: string;
  readonly items: readonly VerticalBarItem[];
  readonly emptyMessage?: string;
  /** Compact x-axis tick mode for 24-hour histograms (shows 00, 04, 08, 12, 16, 20). */
  readonly compactTicks?: boolean;
  readonly defaultColorClass?: string;
  readonly testId?: string;
}

const GRAMS_PER_LB = GRAMS_PER_OZ * OZ_PER_LB;

/** Bin canonical integer grams into clean, unit-aware histogram buckets without clipping outliers. */
export function buildWeightHistogramBins(
  weightsGrams: readonly number[],
  weightUnit: WeightUnit,
): VerticalBarItem[] {
  const valid = weightsGrams.filter((g) => Number.isFinite(g) && g > 0);
  if (valid.length === 0) {
    return [];
  }

  if (weightUnit === "kg") {
    const kgVals = valid.map((g) => gramsToKg(g));
    const minVal = Math.min(...kgVals);
    const maxVal = Math.max(...kgVals);
    const step = 2;
    const start = Math.max(0, Math.floor(minVal / step) * step);
    const end = Math.max(start + step, Math.ceil((maxVal + 0.01) / step) * step);
    const bucketCount = Math.max(1, Math.min(8, Math.round((end - start) / step)));
    const actualStep = bucketCount === 8 ? Math.ceil((end - start) / 8) : step;

    const counts = new Array<number>(Math.max(1, Math.ceil((end - start) / actualStep))).fill(0);
    for (const kg of kgVals) {
      const idx = Math.min(counts.length - 1, Math.max(0, Math.floor((kg - start) / actualStep)));
      counts[idx] = (counts[idx] ?? 0) + 1;
    }

    const peak = Math.max(...counts);
    return counts.map((count, idx) => {
      const lo = start + idx * actualStep;
      const hi = lo + actualStep;
      const label = `${lo}–${hi} kg`;
      return {
        id: `kg_${lo}_${hi}`,
        label,
        shortLabel: `${lo}`,
        count,
        isPeak: peak > 0 && count === peak,
        barColorClass: peak > 0 && count === peak ? "bg-primary" : "bg-secondary",
        detail: `${label} • ${count} ${count === 1 ? "catch" : "catches"}`,
      };
    });
  }

  const lbVals = valid.map((g) => g / GRAMS_PER_LB);
  const minVal = Math.min(...lbVals);
  const maxVal = Math.max(...lbVals);
  const baseStep = 5;
  const start = Math.max(0, Math.floor(minVal / baseStep) * baseStep);
  const end = Math.max(start + baseStep, Math.ceil((maxVal + 0.01) / baseStep) * baseStep);
  const rawCount = Math.ceil((end - start) / baseStep);
  const actualStep = rawCount > 8 ? Math.ceil((end - start) / 8 / baseStep) * baseStep : baseStep;

  const counts = new Array<number>(Math.max(1, Math.ceil((end - start) / actualStep))).fill(0);
  for (const lb of lbVals) {
    const idx = Math.min(counts.length - 1, Math.max(0, Math.floor((lb - start) / actualStep)));
    counts[idx] = (counts[idx] ?? 0) + 1;
  }

  const peak = Math.max(...counts);
  return counts.map((count, idx) => {
    const lo = start + idx * actualStep;
    const hi = lo + actualStep - 1;
    const label = `${lo}–${hi} lb`;
    return {
      id: `lb_${lo}_${hi}`,
      label,
      shortLabel: `${lo}`,
      count,
      isPeak: peak > 0 && count === peak,
      barColorClass: peak > 0 && count === peak ? "bg-primary" : "bg-secondary",
      detail: `${label} • ${count} ${count === 1 ? "catch" : "catches"}`,
    };
  });
}

const HOURLY_TICK_INDICES = new Set([0, 4, 8, 12, 16, 20]);

export function SonarVerticalBars({
  title,
  subtitle,
  items,
  emptyMessage = "No catches recorded for this chart yet.",
  compactTicks = false,
  defaultColorClass = "bg-secondary",
  testId,
}: SonarVerticalBarsProps) {
  const hasData = items.some((item) => item.count > 0);
  const maxCount = useMemo(
    () => items.reduce((acc, item) => Math.max(acc, item.count), 0),
    [items],
  );

  const defaultSelectedId = useMemo(() => {
    const peak = items.find((item) => item.isPeak && item.count > 0);
    if (peak) return peak.id;
    const firstNonZero = items.find((item) => item.count > 0);
    return firstNonZero?.id ?? items[0]?.id ?? null;
  }, [items]);

  const [selectedId, setSelectedId] = useState<string | null>(defaultSelectedId);

  useEffect(() => {
    if (!selectedId || !items.some((item) => item.id === selectedId)) {
      setSelectedId(defaultSelectedId);
    }
  }, [defaultSelectedId, items, selectedId]);

  const activeItem = items.find((item) => item.id === selectedId) ?? items[0] ?? null;

  return (
    <article
      data-testid={testId}
      className="rounded-lg bg-surface-container border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md"
    >
      <header className="flex items-start justify-between gap-gutter-sm">
        <h3 className="font-headline text-title-md text-on-surface">{title}</h3>
        {subtitle && (
          <span className="font-mono text-mono-md text-secondary tabular-nums text-right shrink-0">
            {subtitle}
          </span>
        )}
      </header>

      {!hasData ? (
        <p className="font-body text-label-sm text-on-surface-variant py-gutter-md text-center rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md">
          {emptyMessage}
        </p>
      ) : (
        <>
          <div
            className="flex items-end gap-[3px] h-[116px] pt-gutter-sm border-b border-outline-variant pb-[2px]"
            role="group"
            aria-label={title}
          >
            {items.map((item) => {
              const isSelected = activeItem?.id === item.id;
              const pct =
                item.count > 0 && maxCount > 0
                  ? Math.max(8, Math.round((item.count / maxCount) * 100))
                  : 0;
              const fillClass =
                item.barColorClass ?? (item.isPeak ? "bg-primary" : defaultColorClass);

              return (
                <button
                  key={item.id}
                  type="button"
                  aria-pressed={isSelected}
                  aria-label={`${item.label}: ${item.count} ${item.count === 1 ? "catch" : "catches"}`}
                  onClick={() => setSelectedId(item.id)}
                  className={`flex-1 min-w-0 h-full flex flex-col items-center justify-end gap-[3px] rounded-t-[4px] transition-colors duration-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                    isSelected ? "bg-surface-container-high/60" : ""
                  }`}
                >
                  {!compactTicks && (
                    <span
                      className={`font-mono text-[14px] leading-none tabular-nums ${
                        isSelected || item.isPeak ? "text-primary" : "text-on-surface-variant"
                      }`}
                    >
                      {item.count}
                    </span>
                  )}
                  <div className="w-full h-[84px] flex items-end bg-surface-container-lowest/70 overflow-hidden rounded-t-[2px]">
                    {pct > 0 && (
                      <div
                        className={`w-full transition-all duration-100 ${fillClass} ${
                          isSelected ? "opacity-100 ring-1 ring-inset ring-on-surface/50" : "opacity-85"
                        }`}
                        style={{ height: `${pct}%` }}
                      />
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          <div
            className={`flex items-start gap-[3px] ${compactTicks ? "text-[13px]" : "text-[12px]"}`}
            aria-hidden="true"
          >
            {items.map((item, idx) => {
              const showLabel = !compactTicks || HOURLY_TICK_INDICES.has(idx);
              const isSelected = activeItem?.id === item.id;
              return (
                <span
                  key={item.id}
                  className={`flex-1 min-w-0 text-center font-mono tabular-nums leading-tight truncate ${
                    isSelected || item.isPeak ? "text-primary" : "text-on-surface-variant"
                  }`}
                >
                  {showLabel ? (item.shortLabel ?? item.label) : ""}
                </span>
              );
            })}
          </div>

          {activeItem && (
            <div
              data-testid={testId ? `${testId}-readout` : "sonar-vertical-readout"}
              role="status"
              aria-live="polite"
              className="rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm"
            >
              <span className="font-mono text-mono-md text-on-surface tabular-nums">
                {activeItem.detail}
              </span>
              {activeItem.isPeak && activeItem.count > 0 && (
                <span className="px-gutter-xs py-[2px] rounded-sm bg-primary/15 border border-primary/40 font-label text-label-sm text-primary shrink-0">
                  PEAK
                </span>
              )}
            </div>
          )}
        </>
      )}
    </article>
  );
}
