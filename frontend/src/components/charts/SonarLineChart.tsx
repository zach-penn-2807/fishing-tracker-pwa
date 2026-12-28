import { useEffect, useMemo, useState } from "react";
import type { PBPointDTO } from "../../api/client";
import { formatShortDateTime } from "../../utils/datetime";
import { formatWeight, type WeightUnit } from "../../utils/formatting";

export interface SonarLineChartProps {
  readonly title?: string;
  readonly points: readonly PBPointDTO[];
  readonly weightUnit: WeightUnit;
  readonly emptyMessage?: string;
  readonly testId?: string;
}

const SVG_W = 320;
const SVG_H = 152;
const PAD_LEFT = 46;
const PAD_RIGHT = 16;
const PAD_TOP = 18;
const PAD_BOTTOM = 26;
const PLOT_W = SVG_W - PAD_LEFT - PAD_RIGHT;
const PLOT_H = SVG_H - PAD_TOP - PAD_BOTTOM;

function formatCompactDate(iso: string): string {
  const full = formatShortDateTime(iso, " ");
  const parts = full.split(" ");
  const day = parts[0] ?? "";
  const month = parts[1] ?? "";
  const year = /^(\d{4})/.exec(iso.trim())?.[1]?.slice(2) ?? "";
  return year ? `${day} ${month} '${year}` : `${day} ${month}`;
}

export function SonarLineChart({
  title = "Personal Best Progression",
  points,
  weightUnit,
  emptyMessage = "Log catches to track your Personal Best progression.",
  testId,
}: SonarLineChartProps) {
  const [selectedIndex, setSelectedIndex] = useState<number>(Math.max(0, points.length - 1));

  useEffect(() => {
    setSelectedIndex(Math.max(0, points.length - 1));
  }, [points.length]);

  const geometry = useMemo(() => {
    if (points.length === 0) {
      return null;
    }

    const weights = points.map((p) => p.weight_grams);
    const minW = Math.min(...weights);
    const maxW = Math.max(...weights);
    // Add gentle vertical headroom so single-point and flat lines render centered cleanly.
    const padSpan = maxW === minW ? Math.max(1000, Math.round(maxW * 0.1)) : Math.round((maxW - minW) * 0.15);
    const yMin = Math.max(0, minW - padSpan);
    const yMax = maxW + padSpan;
    const yRange = Math.max(1, yMax - yMin);

    const coords = points.map((pt, idx) => {
      const x =
        points.length === 1
          ? PAD_LEFT + PLOT_W / 2
          : PAD_LEFT + (idx / (points.length - 1)) * PLOT_W;
      const y = PAD_TOP + PLOT_H - ((pt.weight_grams - yMin) / yRange) * PLOT_H;
      return { x, y, point: pt };
    });

    // Horizontal-then-vertical step line matching legacy build_pb_progression_chart (shape='hv').
    let stepPath = "";
    coords.forEach((c, idx) => {
      if (idx === 0) {
        stepPath = `M ${c.x} ${c.y}`;
      } else {
        const prev = coords[idx - 1]!;
        stepPath += ` L ${c.x} ${prev.y} L ${c.x} ${c.y}`;
      }
    });

    const baseLineY = PAD_TOP + PLOT_H;
    const areaPath =
      coords.length > 1
        ? `${stepPath} L ${coords[coords.length - 1]!.x} ${baseLineY} L ${coords[0]!.x} ${baseLineY} Z`
        : "";

    return {
      coords,
      stepPath,
      areaPath,
      yMin,
      yMax,
      baseLineY,
    };
  }, [points]);

  const safeIndex = Math.max(0, Math.min(selectedIndex, Math.max(0, points.length - 1)));
  const activePoint = points[safeIndex] ?? null;

  return (
    <article
      data-testid={testId}
      className="rounded-lg bg-surface-container border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md"
    >
      <header className="flex items-start justify-between gap-gutter-sm">
        <h3 className="font-headline text-title-md text-on-surface">{title}</h3>
        {points.length > 0 && (
          <span className="font-mono text-mono-md text-warning tabular-nums shrink-0">
            {points.length} {points.length === 1 ? "milestone" : "milestones"}
          </span>
        )}
      </header>

      {!geometry || !activePoint ? (
        <p className="font-body text-label-sm text-on-surface-variant py-gutter-md text-center rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md">
          {emptyMessage}
        </p>
      ) : (
        <>
          <div className="rounded-sm bg-surface-container-lowest border border-outline-variant p-gutter-xs">
            <svg
              viewBox={`0 0 ${SVG_W} ${SVG_H}`}
              className="w-full h-auto block"
              role="img"
              aria-label={`${title} showing ${points.length} milestones`}
            >
              {/* Horizontal sonar gridlines */}
              {[0, 0.5, 1].map((t) => {
                const y = PAD_TOP + PLOT_H * (1 - t);
                const valGrams = Math.round(geometry.yMin + (geometry.yMax - geometry.yMin) * t);
                return (
                  <g key={t}>
                    <line
                      x1={PAD_LEFT}
                      x2={SVG_W - PAD_RIGHT}
                      y1={y}
                      y2={y}
                      stroke="#2D6348"
                      strokeDasharray={t === 0 ? undefined : "3 3"}
                      strokeWidth="1"
                    />
                    <text
                      x={PAD_LEFT - 6}
                      y={y + 4}
                      textAnchor="end"
                      fill="#98C9AF"
                      fontSize="11"
                      fontFamily="VT323, ui-monospace, monospace"
                    >
                      {weightUnit === "kg"
                        ? `${(valGrams / 1000).toFixed(1)}`
                        : `${Math.round(valGrams / 453.59237)}`}
                    </text>
                  </g>
                );
              })}

              {/* Unit label */}
              <text
                x={PAD_LEFT - 6}
                y={11}
                textAnchor="end"
                fill="#4DE8E0"
                fontSize="10"
                fontFamily="VT323, ui-monospace, monospace"
              >
                {weightUnit === "kg" ? "kg" : "lb"}
              </text>

              {/* Soft emerald fill under step line */}
              {geometry.areaPath && (
                <path d={geometry.areaPath} fill="#10F58A" fillOpacity="0.12" />
              )}

              {/* Step line */}
              {points.length > 1 && (
                <path
                  d={geometry.stepPath}
                  fill="none"
                  stroke="#10F58A"
                  strokeWidth="2.5"
                  strokeLinejoin="round"
                />
              )}

              {/* X-axis start/end labels */}
              <text
                x={PAD_LEFT}
                y={SVG_H - 7}
                textAnchor="start"
                fill="#98C9AF"
                fontSize="11"
                fontFamily="VT323, ui-monospace, monospace"
              >
                {formatCompactDate(points[0]!.caught_at)}
              </text>
              {points.length > 1 && (
                <text
                  x={SVG_W - PAD_RIGHT}
                  y={SVG_H - 7}
                  textAnchor="end"
                  fill="#98C9AF"
                  fontSize="11"
                  fontFamily="VT323, ui-monospace, monospace"
                >
                  {formatCompactDate(points[points.length - 1]!.caught_at)}
                </text>
              )}

              {/* Tappable gold milestone nodes */}
              {geometry.coords.map((coord, idx) => {
                const isSelected = idx === safeIndex;
                return (
                  <g
                    key={`${coord.point.caught_at}_${idx}`}
                    onClick={() => setSelectedIndex(idx)}
                    style={{ cursor: "pointer" }}
                  >
                    <circle cx={coord.x} cy={coord.y} r="13" fill="transparent" />
                    {isSelected && (
                      <circle
                        cx={coord.x}
                        cy={coord.y}
                        r="7.5"
                        fill="none"
                        stroke="#10F58A"
                        strokeWidth="1.5"
                      />
                    )}
                    <circle
                      cx={coord.x}
                      cy={coord.y}
                      r={isSelected ? 5 : 4}
                      fill="#FACC15"
                      stroke="#030A07"
                      strokeWidth="1.5"
                    />
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Accessible touch chips for stepping between PB milestones */}
          {points.length > 1 && (
            <div
              className="flex items-center gap-gutter-xs overflow-x-auto pb-[2px]"
              role="group"
              aria-label="Personal Best milestones"
            >
              {points.map((pt, idx) => {
                const isSelected = idx === safeIndex;
                return (
                  <button
                    key={`${pt.caught_at}_${idx}`}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => setSelectedIndex(idx)}
                    className={`shrink-0 min-h-[38px] px-gutter-sm rounded-sm border font-mono text-mono-md tabular-nums transition-colors duration-100 ${
                      isSelected
                        ? "bg-warning text-on-warning border-warning"
                        : "bg-surface-container-low text-on-surface-variant border-outline-variant"
                    }`}
                  >
                    #{idx + 1} {formatWeight(pt.weight_grams, weightUnit, false)}
                  </button>
                );
              })}
            </div>
          )}

          <div
            data-testid={testId ? `${testId}-readout` : "sonar-line-readout"}
            role="status"
            aria-live="polite"
            className="rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm flex flex-col gap-[2px]"
          >
            <div className="flex items-center justify-between gap-gutter-sm">
              <span className="font-mono text-mono-lg text-warning tabular-nums leading-none">
                {formatWeight(activePoint.weight_grams, weightUnit, false)}
              </span>
              <span className="font-mono text-mono-md text-secondary tabular-nums">
                {formatCompactDate(activePoint.caught_at)}
              </span>
            </div>
            <span className="font-body text-label-sm text-on-surface-variant">
              {activePoint.carp_type} • {activePoint.lake_name} — {activePoint.swim_name}
            </span>
          </div>
        </>
      )}
    </article>
  );
}
