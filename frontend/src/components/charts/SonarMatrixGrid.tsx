import { useEffect, useMemo, useState } from "react";
import type { BaitRigCellDTO } from "../../api/client";
import { formatWeight, type WeightUnit } from "../../utils/formatting";

export interface SonarMatrixGridProps {
  readonly title?: string;
  readonly cells: readonly BaitRigCellDTO[];
  readonly weightUnit: WeightUnit;
  readonly maxBaits?: number;
  readonly maxRigs?: number;
  readonly emptyMessage?: string;
  readonly testId?: string;
}

function getTierClass(count: number, maxCount: number, isSelected: boolean): string {
  const ring = isSelected ? "ring-2 ring-inset ring-warning" : "";
  if (count <= 0 || maxCount <= 0) {
    return `bg-surface-container-lowest text-on-surface-variant/40 border-outline-variant/60 ${ring}`;
  }
  const ratio = count / maxCount;
  if (ratio >= 0.75) {
    return `bg-primary text-on-primary border-primary ${ring}`;
  }
  if (ratio >= 0.4) {
    return `bg-outline text-on-surface border-outline ${ring}`;
  }
  return `bg-surface-container-high text-secondary border-outline-variant ${ring}`;
}

export function SonarMatrixGrid({
  title = "Bait × Rig Performance Matrix",
  cells,
  weightUnit,
  maxBaits = 6,
  maxRigs = 6,
  emptyMessage = "Log catches with both Bait and Rig to unlock this matrix.",
  testId,
}: SonarMatrixGridProps) {
  const matrix = useMemo(() => {
    if (cells.length === 0) {
      return null;
    }

    const baitTotals = new Map<string, number>();
    const rigTotals = new Map<string, number>();
    const cellMap = new Map<string, BaitRigCellDTO>();
    let maxCount = 0;

    for (const cell of cells) {
      baitTotals.set(cell.bait, (baitTotals.get(cell.bait) ?? 0) + cell.catches);
      rigTotals.set(cell.rig, (rigTotals.get(cell.rig) ?? 0) + cell.catches);
      cellMap.set(`${cell.bait}\0${cell.rig}`, cell);
      if (cell.catches > maxCount) {
        maxCount = cell.catches;
      }
    }

    const topBaits = [...baitTotals.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, maxBaits)
      .map(([name]) => name);

    const topRigs = [...rigTotals.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, maxRigs)
      .map(([name]) => name);

    const topCell =
      cells
        .filter((c) => topBaits.includes(c.bait) && topRigs.includes(c.rig))
        .sort((a, b) => b.catches - a.catches || b.max_grams - a.max_grams)[0] ?? null;

    return { topBaits, topRigs, cellMap, maxCount, topCell };
  }, [cells, maxBaits, maxRigs]);

  const [selectedKey, setSelectedKey] = useState<string | null>(
    matrix?.topCell ? `${matrix.topCell.bait}\0${matrix.topCell.rig}` : null,
  );

  useEffect(() => {
    if (!matrix) {
      setSelectedKey(null);
      return;
    }
    if (!selectedKey || !matrix.cellMap.has(selectedKey)) {
      setSelectedKey(matrix.topCell ? `${matrix.topCell.bait}\0${matrix.topCell.rig}` : null);
    }
  }, [matrix, selectedKey]);

  const activeCell =
    matrix && selectedKey ? (matrix.cellMap.get(selectedKey) ?? matrix.topCell) : null;

  return (
    <article
      data-testid={testId}
      className="rounded-lg bg-surface-container border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md"
    >
      <header className="flex items-start justify-between gap-gutter-sm">
        <h3 className="font-headline text-title-md text-on-surface">{title}</h3>
        <span className="font-mono text-mono-md text-secondary tabular-nums shrink-0">
          Tap cell
        </span>
      </header>

      {!matrix ? (
        <p className="font-body text-label-sm text-on-surface-variant py-gutter-md text-center rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md">
          {emptyMessage}
        </p>
      ) : (
        <>
          <div className="overflow-x-auto -mx-gutter-xs px-gutter-xs pb-gutter-xs">
            <table className="w-full border-separate border-spacing-[4px] min-w-[280px]">
              <thead>
                <tr>
                  <th className="text-left font-label text-label-sm text-on-surface-variant pr-gutter-xs pb-gutter-xs">
                    Bait \ Rig
                  </th>
                  {matrix.topRigs.map((rig) => (
                    <th
                      key={rig}
                      className="text-center font-label text-label-sm text-secondary px-gutter-xs pb-gutter-xs max-w-[74px] truncate"
                      title={rig}
                    >
                      {rig}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrix.topBaits.map((bait) => (
                  <tr key={bait}>
                    <th
                      scope="row"
                      className="text-left font-body text-label-sm text-on-surface pr-gutter-xs max-w-[96px] truncate"
                      title={bait}
                    >
                      {bait}
                    </th>
                    {matrix.topRigs.map((rig) => {
                      const key = `${bait}\0${rig}`;
                      const cell = matrix.cellMap.get(key);
                      const count = cell?.catches ?? 0;
                      const isSelected = activeCell?.bait === bait && activeCell?.rig === rig;
                      return (
                        <td key={rig} className="p-0">
                          <button
                            type="button"
                            disabled={count === 0}
                            aria-pressed={isSelected}
                            aria-label={`${bait} + ${rig}: ${count} ${count === 1 ? "catch" : "catches"}`}
                            onClick={() => cell && setSelectedKey(key)}
                            className={`w-full min-w-[42px] min-h-[40px] rounded-sm border font-mono text-mono-md tabular-nums flex items-center justify-center transition-colors duration-100 ${getTierClass(
                              count,
                              matrix.maxCount,
                              isSelected,
                            )}`}
                          >
                            {count > 0 ? count : "·"}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {activeCell && (
            <div
              data-testid={testId ? `${testId}-readout` : "sonar-matrix-readout"}
              role="status"
              aria-live="polite"
              className="rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm flex flex-col gap-[2px]"
            >
              <span className="font-headline text-label-sm text-primary">
                {activeCell.bait} + {activeCell.rig}
              </span>
              <span className="font-mono text-mono-md text-on-surface tabular-nums">
                {activeCell.catches} {activeCell.catches === 1 ? "catch" : "catches"}
                {activeCell.max_grams > 0
                  ? ` • PB ${formatWeight(activeCell.max_grams, weightUnit, false)}`
                  : ""}
                {activeCell.avg_grams > 0
                  ? ` • Avg ${formatWeight(activeCell.avg_grams, weightUnit, false)}`
                  : ""}
              </span>
            </div>
          )}
        </>
      )}
    </article>
  );
}
