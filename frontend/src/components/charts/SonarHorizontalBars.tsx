import { useEffect, useMemo, useState } from "react";
import type { CategoryStatDTO } from "../../api/client";
import { formatWeight, type WeightUnit } from "../../utils/formatting";

export interface SonarHorizontalBarsProps {
  readonly title: string;
  readonly subtitle?: string;
  readonly items: readonly CategoryStatDTO[];
  readonly weightUnit: WeightUnit;
  readonly maxItems?: number;
  readonly barColorClass?: string;
  /** Show Option B closed-stint h/fish badges ONLY for swim efficiency. */
  readonly showEffortBadge?: boolean;
  readonly emptyMessage?: string;
  readonly testId?: string;
}

export function SonarHorizontalBars({
  title,
  subtitle,
  items,
  weightUnit,
  maxItems = 12,
  barColorClass = "bg-primary",
  showEffortBadge = false,
  emptyMessage = "No catches recorded for this breakdown yet.",
  testId,
}: SonarHorizontalBarsProps) {
  const visibleItems = useMemo(() => items.slice(0, maxItems), [items, maxItems]);
  const hasData = visibleItems.some((item) => item.catches > 0);
  const maxCatches = useMemo(
    () => visibleItems.reduce((acc, item) => Math.max(acc, item.catches), 0),
    [visibleItems],
  );

  const [selectedLabel, setSelectedLabel] = useState<string | null>(
    visibleItems[0]?.label ?? null,
  );

  useEffect(() => {
    if (!selectedLabel || !visibleItems.some((item) => item.label === selectedLabel)) {
      setSelectedLabel(visibleItems[0]?.label ?? null);
    }
  }, [selectedLabel, visibleItems]);

  const activeItem =
    visibleItems.find((item) => item.label === selectedLabel) ?? visibleItems[0] ?? null;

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
          <div className="flex flex-col gap-gutter-xs" role="group" aria-label={title}>
            {visibleItems.map((item, idx) => {
              const isSelected = activeItem?.label === item.label;
              const pct =
                item.catches > 0 && maxCatches > 0
                  ? Math.max(4, Math.round((item.catches / maxCatches) * 100))
                  : 0;
              const rowFill =
                idx === 0 ? barColorClass : isSelected ? "bg-primary" : "bg-outline";

              return (
                <button
                  key={item.label}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => setSelectedLabel(item.label)}
                  className={`w-full min-h-touch-min rounded-sm px-gutter-sm py-gutter-xs border text-left flex flex-col justify-center gap-gutter-xs transition-colors duration-100 active:scale-[0.99] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                    isSelected
                      ? "bg-surface-container-high border-primary"
                      : "bg-surface-container-low border-outline-variant"
                  }`}
                >
                  <div className="flex items-center justify-between gap-gutter-sm">
                    <span className="font-body text-label-sm font-medium text-on-surface truncate">
                      {item.label}
                    </span>
                    <div className="flex items-center gap-gutter-xs shrink-0">
                      {showEffortBadge && item.hours_per_fish != null && (
                        <span className="px-gutter-xs py-[1px] rounded-sm bg-surface-container border border-outline-variant font-mono text-[14px] text-secondary tabular-nums leading-tight">
                          {item.hours_per_fish.toFixed(1)} h/fish
                        </span>
                      )}
                      <span
                        className={`font-mono text-mono-md tabular-nums leading-none ${
                          idx === 0 || isSelected ? "text-primary" : "text-on-surface-variant"
                        }`}
                      >
                        {item.catches}
                      </span>
                    </div>
                  </div>
                  <div className="w-full h-2 bg-surface-container-lowest overflow-hidden rounded-[2px]">
                    {pct > 0 && (
                      <div className={`h-full ${rowFill}`} style={{ width: `${pct}%` }} />
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {activeItem && (
            <div
              data-testid={testId ? `${testId}-readout` : "sonar-horizontal-readout"}
              role="status"
              aria-live="polite"
              className="rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm flex flex-col gap-[2px]"
            >
              <span className="font-headline text-label-sm text-primary">{activeItem.label}</span>
              <span className="font-mono text-mono-md text-on-surface tabular-nums">
                {activeItem.catches} {activeItem.catches === 1 ? "catch" : "catches"} (
                {activeItem.mirrors}M/{activeItem.commons}C)
                {activeItem.max_grams > 0
                  ? ` • PB ${formatWeight(activeItem.max_grams, weightUnit, false)}`
                  : ""}
                {activeItem.avg_grams > 0
                  ? ` • Avg ${formatWeight(activeItem.avg_grams, weightUnit, false)}`
                  : ""}
              </span>
              {showEffortBadge && activeItem.hours_fished != null && (
                <span className="font-mono text-mono-md text-secondary tabular-nums">
                  Closed effort: {activeItem.hours_fished.toFixed(1)}h
                  {activeItem.hours_per_fish != null
                    ? ` • ${activeItem.hours_per_fish.toFixed(1)} h/fish`
                    : ""}
                </span>
              )}
            </div>
          )}
        </>
      )}
    </article>
  );
}
