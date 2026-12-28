import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiClient,
  toApiError,
  type ComparisonMode,
  type ComparisonResponseDTO,
  type ComparisonSideDTO,
} from "../../api/client";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { useApp } from "../../context/AppContext";
import { formatCarpRatio, formatWeight } from "../../utils/formatting";
import { MOON_PHASES, UK_SEASONS } from "./filterUtils";

export interface ComparePanelProps {
  readonly onSwitchToStats: () => void;
}

const COMPARE_DIMENSIONS: readonly {
  readonly id: ComparisonMode;
  readonly label: string;
}[] = [
  { id: "lake", label: "Lake" },
  { id: "swim", label: "Swim" },
  { id: "bait", label: "Bait" },
  { id: "season", label: "Season" },
  { id: "moon", label: "Moon" },
] as const;

const DIMENSION_NOUNS: Readonly<Record<ComparisonMode, string>> = {
  lake: "lakes",
  swim: "swims",
  bait: "baits",
  season: "seasons",
  moon: "moon phases",
};

function deduplicateStrings(items: readonly string[]): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const raw of items) {
    const cleaned = raw.trim();
    const key = cleaned.toLowerCase();
    if (cleaned && !seen.has(key)) {
      seen.add(key);
      result.push(cleaned);
    }
  }
  return result;
}

interface CompareRowSpec {
  readonly id: string;
  readonly label: string;
  readonly valA: string;
  readonly valB: string;
  readonly numA?: number | null;
  readonly numB?: number | null;
  readonly lowerWins?: boolean;
  readonly isText?: boolean;
}

function formatRodSummary(side: ComparisonSideDTO): string {
  if (side.total === 0) {
    return "—";
  }
  const left = side.rods.Left?.total ?? 0;
  const mid = side.rods.Middle?.total ?? 0;
  const right = side.rods.Right?.total ?? 0;
  return `L${left} / M${mid} / R${right}`;
}

function formatSideCountMeta(mode: ComparisonMode, side: ComparisonSideDTO | undefined): string {
  if (!side) {
    return "—";
  }
  if (mode === "lake" || mode === "season") {
    if (side.closed_sessions != null) {
      return `${side.closed_sessions} ${side.closed_sessions === 1 ? "trip" : "trips"}`;
    }
  }
  return `${side.total} ${side.total === 1 ? "catch" : "catches"}`;
}

export function ComparePanel({ onSwitchToStats }: ComparePanelProps) {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    setActiveTab,
    sessionDataVersion,
  } = useApp();
  const isOfflineMode = !isOnline || isColdOfflineBoot;

  const [mode, setMode] = useState<ComparisonMode>("lake");
  const [lakeScope, setLakeScope] = useState<string>("");
  const [valueA, setValueA] = useState<string>("");
  const [valueB, setValueB] = useState<string>("");

  const [comparison, setComparison] = useState<ComparisonResponseDTO | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const reqIdRef = useRef(0);

  const knownLakes = useMemo(
    () => deduplicateStrings(bootstrap?.tackle.lakes ?? []),
    [bootstrap?.tackle.lakes],
  );

  const options = useMemo<string[]>(() => {
    if (mode === "lake") {
      return knownLakes;
    }
    if (mode === "season") {
      return [...UK_SEASONS];
    }
    if (mode === "moon") {
      return [...MOON_PHASES];
    }
    if (mode === "bait") {
      return deduplicateStrings(bootstrap?.tackle.baits ?? []);
    }
    // mode === "swim": scope to selected lake if chosen, else union of all swims
    const swimsByLake = bootstrap?.tackle.swims_by_lake ?? {};
    if (lakeScope) {
      const targetKey = lakeScope.trim().toLowerCase();
      for (const [k, list] of Object.entries(swimsByLake)) {
        if (k.trim().toLowerCase() === targetKey) {
          return deduplicateStrings(list);
        }
      }
      return [];
    }
    const allSwims: string[] = [];
    for (const list of Object.values(swimsByLake)) {
      allSwims.push(...list);
    }
    return deduplicateStrings(allSwims);
  }, [bootstrap?.tackle.baits, bootstrap?.tackle.swims_by_lake, knownLakes, lakeScope, mode]);

  // Keep Group A and Group B synchronized with valid options when mode/scope changes.
  useEffect(() => {
    if (options.length === 0) {
      setValueA("");
      setValueB("");
      return;
    }
    const hasA = options.includes(valueA);
    const hasB = options.includes(valueB);
    if (!hasA) {
      const nextA = options[0] ?? "";
      setValueA(nextA);
      if (!hasB || valueB === nextA) {
        setValueB(options[1] ?? nextA);
      }
    } else if (!hasB) {
      const alt = options.find((opt) => opt !== valueA) ?? valueA;
      setValueB(alt);
    }
  }, [options, valueA, valueB]);

  const hasEnoughOptions = options.length >= 2;
  const isSameGroup = hasEnoughOptions && valueA !== "" && valueA === valueB;
  const alternativeOption = useMemo(
    () => options.find((opt) => opt !== valueA) ?? "",
    [options, valueA],
  );

  const loadComparison = useCallback(async () => {
    if (
      isOfflineMode ||
      !hasEnoughOptions ||
      !valueA ||
      !valueB ||
      valueA === valueB
    ) {
      setComparison(null);
      setIsLoading(false);
      setErrorMsg(null);
      return;
    }

    const reqId = ++reqIdRef.current;
    setIsLoading(true);
    setErrorMsg(null);

    try {
      const { data, error, response } = await apiClient.GET("/api/analytics/compare", {
        params: {
          query: {
            mode,
            value_a: valueA,
            value_b: valueB,
            lake_name: mode !== "lake" && lakeScope ? lakeScope : undefined,
          },
        },
      });
      if (reqId !== reqIdRef.current) return;
      if (error || !data) {
        throw toApiError(response, error);
      }
      setComparison(data);
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setComparison(null);
      setErrorMsg(err instanceof Error ? err.message : "Unable to load comparison.");
    } finally {
      if (reqId === reqIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [hasEnoughOptions, isOfflineMode, lakeScope, mode, valueA, valueB]);

  useEffect(() => {
    void loadComparison();
  }, [loadComparison, sessionDataVersion]);

  const handleSwap = () => {
    if (!hasEnoughOptions || isSameGroup) return;
    const prevA = valueA;
    const prevB = valueB;
    setValueA(prevB);
    setValueB(prevA);
  };

  if (isOfflineMode) {
    return (
      <section
        data-testid="compare-offline-state"
        aria-label="Offline Compare fallback"
        className="rounded-lg bg-surface-container border border-offline p-gutter-lg flex flex-col gap-gutter-md"
      >
        <div className="flex items-center gap-gutter-sm">
          <PixelIcon name="status-offline" size={20} />
          <h2 className="font-headline text-title-md text-offline">
            Offline — Compare Paused
          </h2>
        </div>
        <p className="font-body text-body-md text-on-surface-variant">
          Side-by-side comparisons need a mobile signal to query the server.
          Your cached Effort Summary KPIs and charts remain available offline in Stats.
        </p>
        <button
          type="button"
          onClick={onSwitchToStats}
          className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-surface-container-high text-primary border border-primary font-headline text-label-md uppercase active:scale-[0.98] transition-transform duration-100"
        >
          View Stats Offline
        </button>
      </section>
    );
  }

  const sideA = comparison?.mode === mode ? comparison.side_a : undefined;
  const sideB = comparison?.mode === mode ? comparison.side_b : undefined;

  const rows: CompareRowSpec[] = [];
  if (sideA && sideB) {
    rows.push(
      {
        id: "total",
        label: "Total Catches",
        valA: String(sideA.total),
        valB: String(sideB.total),
        numA: sideA.total,
        numB: sideB.total,
      },
      {
        id: "pb",
        label: "Personal Best",
        valA: sideA.max_grams > 0 ? formatWeight(sideA.max_grams, weightUnit, false) : "—",
        valB: sideB.max_grams > 0 ? formatWeight(sideB.max_grams, weightUnit, false) : "—",
        numA: sideA.max_grams,
        numB: sideB.max_grams,
      },
      {
        id: "avg",
        label: "Avg Weight",
        valA: sideA.avg_grams > 0 ? formatWeight(sideA.avg_grams, weightUnit, false) : "—",
        valB: sideB.avg_grams > 0 ? formatWeight(sideB.avg_grams, weightUnit, false) : "—",
        numA: sideA.avg_grams,
        numB: sideB.avg_grams,
      },
    );

    // Effort Math Trap: ONLY render trip/stint effort rows when returned non-null by the backend.
    if (sideA.closed_sessions != null || sideB.closed_sessions != null) {
      rows.push({
        id: "closed-sessions",
        label: "Closed Sessions",
        valA: sideA.closed_sessions != null ? String(sideA.closed_sessions) : "—",
        valB: sideB.closed_sessions != null ? String(sideB.closed_sessions) : "—",
        numA: sideA.closed_sessions ?? 0,
        numB: sideB.closed_sessions ?? 0,
      });
    }
    if (sideA.hours_fished != null || sideB.hours_fished != null) {
      rows.push({
        id: "hours-fished",
        label: "Hours Fished",
        valA: sideA.hours_fished != null ? `${sideA.hours_fished.toFixed(1)}h` : "—",
        valB: sideB.hours_fished != null ? `${sideB.hours_fished.toFixed(1)}h` : "—",
        numA: sideA.hours_fished ?? 0,
        numB: sideB.hours_fished ?? 0,
      });
    }
    if (sideA.hours_per_fish != null || sideB.hours_per_fish != null) {
      rows.push({
        id: "hours-per-fish",
        label: "Hours / Fish",
        valA: sideA.hours_per_fish != null ? `${sideA.hours_per_fish.toFixed(1)}h` : "—",
        valB: sideB.hours_per_fish != null ? `${sideB.hours_per_fish.toFixed(1)}h` : "—",
        numA: sideA.hours_per_fish,
        numB: sideB.hours_per_fish,
        lowerWins: true,
      });
    }
    if (sideA.blank_rate_pct != null || sideB.blank_rate_pct != null) {
      rows.push({
        id: "blank-rate",
        label: "Blank Rate",
        valA: sideA.blank_rate_pct != null ? `${sideA.blank_rate_pct.toFixed(1)}%` : "—",
        valB: sideB.blank_rate_pct != null ? `${sideB.blank_rate_pct.toFixed(1)}%` : "—",
        numA: sideA.blank_rate_pct,
        numB: sideB.blank_rate_pct,
        lowerWins: true,
      });
    }

    rows.push(
      {
        id: "split",
        label: "Mirror / Common",
        valA: sideA.total > 0 ? formatCarpRatio(sideA.mirrors, sideA.commons) : "—",
        valB: sideB.total > 0 ? formatCarpRatio(sideB.mirrors, sideB.commons) : "—",
        isText: true,
      },
      {
        id: "rods",
        label: "Rods (L / M / R)",
        valA: formatRodSummary(sideA),
        valB: formatRodSummary(sideB),
        isText: true,
      },
    );
  }

  const zeroSide =
    sideA && sideB
      ? sideA.total === 0 && (sideA.closed_sessions ?? 0) === 0
        ? sideA
        : sideB.total === 0 && (sideB.closed_sessions ?? 0) === 0
          ? sideB
          : null
      : null;

  const isCatchOnlyMode = Boolean(
    sideA && sideB && !sideA.effort_safe && !sideB.effort_safe,
  );

  return (
    <div data-testid="compare-panel" className="flex flex-col gap-gutter-md">
      {/* Header + Swap Button */}
      <div className="flex items-center justify-between gap-gutter-sm">
        <div className="flex items-center gap-gutter-sm">
          <PixelIcon name="ui-compare" size={18} />
          <h2 className="font-headline text-headline-md text-on-surface">
            Compare A vs. B
          </h2>
        </div>

        <button
          type="button"
          onClick={handleSwap}
          disabled={!hasEnoughOptions || isSameGroup}
          className="inline-flex items-center gap-gutter-xs min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-secondary border border-outline-variant font-label text-label-md transition-colors duration-100 hover:border-secondary active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed"
        >
          <PixelIcon name="ui-compare" size={14} />
          <span>Swap</span>
        </button>
      </div>

      {/* 5-Dimension Selector Chips */}
      <div
        role="tablist"
        aria-label="Comparison dimension"
        className="grid grid-cols-5 gap-[4px] p-[4px] rounded bg-surface-container-low border border-outline-variant"
      >
        {COMPARE_DIMENSIONS.map((dim) => {
          const selected = mode === dim.id;
          return (
            <button
              key={dim.id}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => {
                setMode(dim.id);
                setComparison(null);
              }}
              className={`min-h-touch-min px-[2px] rounded-sm border font-headline text-[11px] leading-tight transition-colors duration-100 active:scale-[0.98] ${
                selected
                  ? "bg-primary text-on-primary border-primary"
                  : "text-on-surface-variant border-transparent hover:text-on-surface"
              }`}
            >
              {dim.label}
            </button>
          );
        })}
      </div>

      {/* Optional Lake Scope Selector (Swim, Bait, Season, Moon) */}
      {mode !== "lake" && knownLakes.length > 0 && (
        <label className="flex items-center justify-between gap-gutter-sm rounded bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-xs">
          <span className="font-headline text-label-sm text-on-surface-variant shrink-0">
            Lake Scope
          </span>
          <select
            aria-label="Comparison lake scope"
            value={lakeScope}
            onChange={(e) => setLakeScope(e.target.value)}
            className="min-h-touch-min max-w-[65%] rounded-sm bg-surface-container border border-outline-variant px-gutter-sm font-body text-body-md text-on-surface focus:border-primary focus:outline-none"
          >
            <option value="">All Lakes</option>
            {knownLakes.map((lake) => (
              <option key={lake} value={lake}>
                {lake}
              </option>
            ))}
          </select>
        </label>
      )}

      {/* Insufficient Options (<2) Empty State */}
      {!hasEnoughOptions ? (
        <section
          data-testid="compare-insufficient-options"
          className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-xl flex flex-col items-center text-center gap-gutter-md"
        >
          <PixelIcon name="badge-blank" size={28} />
          <div className="flex flex-col gap-gutter-xs">
            <h3 className="font-headline text-headline-md text-on-surface">
              Need at least 2 {DIMENSION_NOUNS[mode]}
            </h3>
            <p className="font-body text-body-md text-on-surface-variant">
              Log catches across at least two distinct {DIMENSION_NOUNS[mode]}
              {mode !== "lake" && lakeScope ? ` at ${lakeScope}` : ""} to compare them head-to-head.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setActiveTab("log")}
            className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-primary text-on-primary font-headline text-label-md uppercase active:scale-[0.98]"
          >
            Go to Log
          </button>
        </section>
      ) : (
        <>
          {/* Side-by-Side Group A vs. Group B Selectors */}
          <div className="grid grid-cols-2 gap-gutter-sm items-stretch">
            <div className="rounded bg-surface-container-low border border-primary p-gutter-md flex flex-col gap-gutter-xs">
              <div className="flex items-center justify-between gap-gutter-xs">
                <span className="inline-flex items-center px-gutter-sm py-[2px] rounded-sm bg-primary text-on-primary font-headline text-label-sm">
                  GROUP A
                </span>
                <span className="font-mono text-[14px] text-primary tabular-nums truncate">
                  {formatSideCountMeta(mode, sideA)}
                </span>
              </div>
              <select
                aria-label="Select Group A"
                value={valueA}
                onChange={(e) => setValueA(e.target.value)}
                className="w-full min-h-touch-min rounded-sm bg-surface-container border border-outline-variant px-gutter-sm font-body text-body-md text-on-surface focus:border-primary focus:outline-none"
              >
                {options.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>

            <div
              className={`rounded bg-surface-container-low border p-gutter-md flex flex-col gap-gutter-xs ${
                isSameGroup ? "border-warning" : "border-secondary"
              }`}
            >
              <div className="flex items-center justify-between gap-gutter-xs">
                <span
                  className={`inline-flex items-center px-gutter-sm py-[2px] rounded-sm font-headline text-label-sm ${
                    isSameGroup
                      ? "bg-warning text-on-warning"
                      : "bg-secondary text-on-secondary"
                  }`}
                >
                  GROUP B
                </span>
                <span
                  className={`font-mono text-[14px] tabular-nums truncate ${
                    isSameGroup ? "text-warning" : "text-secondary"
                  }`}
                >
                  {isSameGroup ? "Same!" : formatSideCountMeta(mode, sideB)}
                </span>
              </div>
              <select
                aria-label="Select Group B"
                value={valueB}
                onChange={(e) => setValueB(e.target.value)}
                className={`w-full min-h-touch-min rounded-sm bg-surface-container border px-gutter-sm font-body text-body-md text-on-surface focus:outline-none ${
                  isSameGroup
                    ? "border-warning focus:border-warning"
                    : "border-outline-variant focus:border-secondary"
                }`}
              >
                {options.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Same Group Selected Warning Card */}
          {isSameGroup && (
            <section
              role="alert"
              data-testid="compare-same-group"
              className="rounded-lg bg-surface-container-low border border-warning p-gutter-xl flex flex-col items-center text-center gap-gutter-md"
            >
              <div className="w-12 h-12 rounded-sm bg-surface-container border border-warning flex items-center justify-center">
                <PixelIcon name="status-offline" size={24} />
              </div>
              <div className="flex flex-col gap-gutter-xs">
                <h3 className="font-headline text-headline-md text-warning">
                  Same Group Selected
                </h3>
                <p className="font-body text-body-md text-on-surface-variant">
                  Group A and Group B are both set to{" "}
                  <span className="text-on-surface font-medium">{valueA}</span>.
                  Pick a different Group B to compare metrics head-to-head.
                </p>
              </div>
              {alternativeOption && (
                <button
                  type="button"
                  onClick={() => setValueB(alternativeOption)}
                  className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-warning text-on-warning font-headline text-label-md active:scale-[0.98]"
                >
                  Compare with {alternativeOption} Instead
                </button>
              )}
            </section>
          )}

          {/* Error Retry State */}
          {!isSameGroup && errorMsg && (
            <section
              role="alert"
              className="rounded-lg bg-surface-container border border-danger p-gutter-lg flex flex-col items-center text-center gap-gutter-sm"
            >
              <p className="font-body text-body-md text-danger">{errorMsg}</p>
              <button
                type="button"
                onClick={() => void loadComparison()}
                className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-surface-container-high border border-outline text-primary font-headline text-label-md"
              >
                Retry
              </button>
            </section>
          )}

          {/* Loading Skeleton */}
          {!isSameGroup && isLoading && !sideA && (
            <div
              data-testid="compare-loading-skeleton"
              aria-busy="true"
              className="flex flex-col gap-gutter-sm animate-pulse"
            >
              {Array.from({ length: 4 }, (_, idx) => (
                <div
                  key={idx}
                  className="h-20 rounded bg-surface-container border border-outline-variant"
                />
              ))}
            </div>
          )}

          {/* Head-to-Head Metrics */}
          {!isSameGroup && sideA && sideB && (
            <section aria-labelledby="compare-rows-heading" className="flex flex-col gap-gutter-sm">
              <div className="flex items-center justify-between gap-gutter-sm">
                <h3
                  id="compare-rows-heading"
                  className="font-headline text-title-md text-on-surface"
                >
                  Head-to-Head Metrics
                </h3>
                <div className="flex items-center gap-gutter-sm min-w-0">
                  <span className="inline-flex items-center gap-gutter-xs font-label text-label-sm text-primary max-w-[96px]">
                    <span className="w-2.5 h-2.5 bg-primary inline-block shrink-0" />
                    <span className="truncate">{sideA.value}</span>
                  </span>
                  <span className="inline-flex items-center gap-gutter-xs font-label text-label-sm text-secondary max-w-[96px]">
                    <span className="w-2.5 h-2.5 bg-secondary inline-block shrink-0" />
                    <span className="truncate">{sideB.value}</span>
                  </span>
                </div>
              </div>

              <div className="flex flex-col gap-gutter-sm">
                {rows.map((row) => {
                  let aLeads = false;
                  let bLeads = false;
                  let pctA = 50;
                  let pctB = 50;
                  let showBar = false;

                  if (!row.isText && row.numA != null && row.numB != null) {
                    const nA = row.numA;
                    const nB = row.numB;
                    if (nA !== nB) {
                      if (row.lowerWins) {
                        aLeads = nA < nB;
                        bLeads = nB < nA;
                      } else {
                        aLeads = nA > nB;
                        bLeads = nB > nA;
                      }
                    }
                    const sum = Math.max(0, nA) + Math.max(0, nB);
                    if (sum > 0) {
                      pctA = Math.round((Math.max(0, nA) / sum) * 100);
                      pctB = 100 - pctA;
                      showBar = true;
                    }
                  } else if (!row.isText) {
                    // One side null, other side present
                    if (row.numA != null && row.numB == null) {
                      pctA = 100;
                      pctB = 0;
                      showBar = true;
                    } else if (row.numB != null && row.numA == null) {
                      pctA = 0;
                      pctB = 100;
                      showBar = true;
                    }
                  }

                  return (
                    <div
                      key={row.id}
                      data-testid={`compare-row-${row.id}`}
                      className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs"
                    >
                      <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-gutter-xs">
                        <span
                          className={`${
                            row.isText ? "font-mono text-[14px] leading-tight" : "font-mono text-mono-lg whitespace-nowrap"
                          } tabular-nums ${aLeads ? "text-primary" : "text-on-surface"}`}
                        >
                          {row.valA}
                        </span>
                        <span className="font-headline text-label-sm text-on-surface-variant text-center px-gutter-xs">
                          {row.label}
                        </span>
                        <span
                          className={`${
                            row.isText ? "font-mono text-[14px] leading-tight" : "font-mono text-mono-lg whitespace-nowrap"
                          } tabular-nums text-right ${bLeads ? "text-secondary" : "text-on-surface"}`}
                        >
                          {row.valB}
                        </span>
                      </div>

                      {showBar && (
                        <div className="w-full h-1.5 bg-surface-container-lowest flex overflow-hidden mt-[2px]">
                          <div className="h-full bg-primary" style={{ width: `${pctA}%` }} />
                          <div className="h-full bg-secondary" style={{ width: `${pctB}%` }} />
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* Zero-Catch Side Notice */}
              {zeroSide && (
                <div
                  data-testid="compare-zero-side-note"
                  className="rounded bg-surface-container-low border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm"
                >
                  <p className="font-body text-label-sm text-on-surface-variant">
                    No recorded catches yet for{" "}
                    <span className="text-on-surface font-medium">{zeroSide.value}</span>
                    {mode !== "lake" && lakeScope ? ` at ${lakeScope}` : ""}.
                  </p>
                  {mode === "lake" && (
                    <button
                      type="button"
                      onClick={() => setActiveTab("log")}
                      className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-primary text-primary font-headline text-label-sm"
                    >
                      Log Session at {zeroSide.value}
                    </button>
                  )}
                </div>
              )}

              {/* Effort Math Trap Plain-English Note (Bait / Moon catch-only modes) */}
              {isCatchOnlyMode && (
                <p
                  data-testid="compare-effort-note"
                  className="rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm font-body text-label-sm text-on-surface-variant"
                >
                  Trip-level effort metrics (Closed Sessions, Hours Fished, Hours / Fish, and Blank Rate) are hidden for{" "}
                  {mode === "bait" ? "bait" : "moon phase"} comparisons because a single session can span multiple{" "}
                  {mode === "bait" ? "baits" : "moon phases"}.
                </p>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
