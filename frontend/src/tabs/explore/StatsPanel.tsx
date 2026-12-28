import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiClient, toApiError, type AnalyticsSnapshotDTO } from "../../api/client";
import { ChartRenderer } from "../../components/charts/ChartRenderer";
import { SonarSplitBar } from "../../components/charts/SonarSplitBar";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { useApp } from "../../context/AppContext";
import {
  loadCachedAnalyticsSnapshot,
  saveCachedAnalyticsSnapshot,
} from "../../offline/queueStore";
import { formatWeight } from "../../utils/formatting";

type ChartGroupTab = "overview" | "swims" | "conditions";

export interface StatsPanelProps {
  readonly onAllTimePbResolved?: (pbGrams: number | null) => void;
}

const CHART_GROUP_TABS: readonly { readonly id: ChartGroupTab; readonly label: string }[] = [
  { id: "overview", label: "Overview & Timing" },
  { id: "swims", label: "Swims & Tackle" },
  { id: "conditions", label: "Conditions & Moon" },
] as const;

export function StatsPanel({ onAllTimePbResolved }: StatsPanelProps) {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    setActiveTab,
    sessionDataVersion,
  } = useApp();

  const isOfflineMode = !isOnline || isColdOfflineBoot;
  const isDemoMode = Boolean(bootstrap?.is_demo_mode);

  const [selectedLake, setSelectedLake] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<AnalyticsSnapshotDTO | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [usingCachedSnapshot, setUsingCachedSnapshot] = useState<boolean>(false);
  const [cachedScopeLabel, setCachedScopeLabel] = useState<string>("All Lakes");
  const [chartTab, setChartTab] = useState<ChartGroupTab>("overview");

  const reqIdRef = useRef(0);
  const onPbRef = useRef(onAllTimePbResolved);
  onPbRef.current = onAllTimePbResolved;

  const knownLakes = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    for (const raw of bootstrap?.tackle.lakes ?? []) {
      const cleaned = raw.trim();
      const key = cleaned.toLowerCase();
      if (cleaned && !seen.has(key)) {
        seen.add(key);
        list.push(cleaned);
      }
    }
    return list;
  }, [bootstrap?.tackle.lakes]);

  const loadSnapshot = useCallback(async () => {
    const reqId = ++reqIdRef.current;
    setIsLoading(true);
    setErrorMsg(null);

    if (isOfflineMode) {
      if (!isDemoMode) {
        const cached = loadCachedAnalyticsSnapshot();
        if (cached) {
          setSnapshot(cached.snapshot);
          setUsingCachedSnapshot(true);
          setCachedScopeLabel(cached.lakeScope ?? "All Lakes");
          setIsLoading(false);
          return;
        }
      }
      setSnapshot(null);
      setUsingCachedSnapshot(false);
      setErrorMsg("Offline — reconnect to load Explore stats and charts.");
      setIsLoading(false);
      return;
    }

    try {
      const { data, error, response } = await apiClient.GET("/api/analytics/snapshot", {
        params: {
          query: selectedLake ? { lake_name: selectedLake } : {},
        },
      });
      if (reqId !== reqIdRef.current) return;
      if (error || !data) {
        throw toApiError(response, error);
      }

      setSnapshot(data);
      setUsingCachedSnapshot(false);

      if (!selectedLake) {
        const pb = data.summary.personal_best_grams;
        onPbRef.current?.(pb > 0 ? pb : null);
      }

      // Cache latest snapshot in Live/Test mode (prefer All Lakes so offline view has full context).
      if (!isDemoMode && (!selectedLake || !loadCachedAnalyticsSnapshot())) {
        saveCachedAnalyticsSnapshot({
          snapshot: data,
          lakeScope: selectedLake,
          savedAt: new Date().toISOString(),
        });
      }
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      if (!isDemoMode) {
        const cached = loadCachedAnalyticsSnapshot();
        if (cached) {
          setSnapshot(cached.snapshot);
          setUsingCachedSnapshot(true);
          setCachedScopeLabel(cached.lakeScope ?? "All Lakes");
          setErrorMsg(null);
          setIsLoading(false);
          return;
        }
      }
      setUsingCachedSnapshot(false);
      setErrorMsg(err instanceof Error ? err.message : "Unable to load analytics snapshot.");
    } finally {
      if (reqId === reqIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [isDemoMode, isOfflineMode, selectedLake]);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot, sessionDataVersion]);

  if (isLoading && !snapshot) {
    return (
      <section
        data-testid="stats-loading-skeleton"
        aria-busy="true"
        className="flex flex-col gap-gutter-md animate-pulse"
      >
        <div className="grid grid-cols-2 gap-gutter-sm">
          {Array.from({ length: 6 }, (_, idx) => (
            <div
              key={idx}
              className="h-24 rounded bg-surface-container border border-outline-variant p-gutter-md"
            />
          ))}
        </div>
        <div className="h-36 rounded-lg bg-surface-container border border-outline-variant" />
      </section>
    );
  }

  if (!snapshot && errorMsg) {
    return (
      <section
        data-testid="stats-error-state"
        className="rounded-lg bg-surface-container border border-offline p-gutter-lg flex flex-col gap-gutter-sm text-center items-center"
      >
        <PixelIcon name="status-offline" size={24} />
        <p className="font-body text-body-md text-on-surface-variant">{errorMsg}</p>
        <button
          type="button"
          onClick={() => void loadSnapshot()}
          className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-surface-container-high border border-outline text-primary font-headline text-label-md"
        >
          Retry
        </button>
      </section>
    );
  }

  if (!snapshot) {
    return null;
  }

  const { summary } = snapshot;
  const isEmptyLogbook =
    summary.total_sessions === 0 && summary.total_catches === 0 && !selectedLake;

  if (isEmptyLogbook) {
    return (
      <section
        data-testid="stats-empty-state"
        className="rounded-lg bg-surface-container border border-outline-variant p-gutter-xl flex flex-col items-center text-center gap-gutter-md"
      >
        <PixelIcon name="badge-blank" size={28} />
        <h2 className="font-headline text-headline-md text-on-surface">No Data Yet</h2>
        <p className="font-body text-body-md text-on-surface-variant">
          Log your first carp session to unlock Effort KPIs, bite windows, and Emerald Sonar charts.
        </p>
        <button
          type="button"
          onClick={() => setActiveTab("log")}
          className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-primary text-on-primary font-headline text-label-md uppercase"
        >
          Go to Log
        </button>
      </section>
    );
  }

  const latestPb =
    snapshot.pb_progression.length > 0
      ? snapshot.pb_progression[snapshot.pb_progression.length - 1]
      : null;

  const openNotice =
    summary.open_sessions_excluded === 1
      ? "1 active session is excluded from closed effort stats (Total Hours, Hours / Fish, and Blank Rate)."
      : summary.open_sessions_excluded > 1
        ? `${summary.open_sessions_excluded} active sessions are excluded from closed effort stats (Total Hours, Hours / Fish, and Blank Rate).`
        : null;

  return (
    <div data-testid="stats-panel" className="flex flex-col gap-gutter-lg">
      {/* Offline Read-Only Cache Banner */}
      {usingCachedSnapshot && (
        <div
          role="status"
          data-testid="stats-offline-banner"
          className="rounded bg-surface-container border border-offline px-gutter-md py-gutter-sm flex items-center gap-gutter-sm"
        >
          <PixelIcon name="status-offline" size={16} />
          <span className="font-body text-label-sm text-offline">
            Offline — showing cached stats ({cachedScopeLabel})
          </span>
        </div>
      )}

      {/* Horizontal Lake Scope Filter Chips */}
      {knownLakes.length > 0 && (
        <div
          role="region"
          aria-label="Stats lake scope"
          className="flex items-center gap-gutter-sm overflow-x-auto pb-gutter-xs"
        >
          <button
            type="button"
            disabled={isOfflineMode}
            aria-pressed={selectedLake === null}
            onClick={() => setSelectedLake(null)}
            className={`shrink-0 min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-md transition-colors duration-100 disabled:opacity-60 ${
              selectedLake === null
                ? "bg-primary text-on-primary border-primary"
                : "bg-surface-container text-on-surface border-outline-variant hover:border-primary"
            }`}
          >
            All Lakes
          </button>
          {knownLakes.map((lake) => {
            const isActive = selectedLake === lake;
            return (
              <button
                key={lake}
                type="button"
                disabled={isOfflineMode}
                aria-pressed={isActive}
                onClick={() => setSelectedLake(lake)}
                className={`shrink-0 min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-md transition-colors duration-100 disabled:opacity-60 ${
                  isActive
                    ? "bg-primary text-on-primary border-primary"
                    : "bg-surface-container text-on-surface border-outline-variant hover:border-primary"
                }`}
              >
                {lake}
              </button>
            );
          })}
        </div>
      )}

      {/* Effort Summary 2-Column KPI Grid */}
      <section aria-labelledby="effort-kpi-heading" className="flex flex-col gap-gutter-sm">
        <div className="flex items-center justify-between gap-gutter-sm">
          <h2 id="effort-kpi-heading" className="font-headline text-title-md text-on-surface">
            Effort Summary
          </h2>
          <span className="font-mono text-mono-md text-secondary tabular-nums">
            {usingCachedSnapshot ? cachedScopeLabel : (selectedLake ?? "All Lakes")}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-gutter-sm">
          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
            <span className="font-headline text-label-sm text-on-surface-variant">
              Total Catches
            </span>
            <span className="font-mono text-mono-lg text-primary tabular-nums leading-none">
              {summary.total_catches}
            </span>
            <span className="font-mono text-mono-md text-secondary tabular-nums leading-none">
              {summary.total_sessions} {summary.total_sessions === 1 ? "session" : "sessions"}
            </span>
          </div>

          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
            <span className="font-headline text-label-sm text-on-surface-variant">Total Hours</span>
            <span className="font-mono text-mono-lg text-secondary tabular-nums leading-none">
              {summary.closed_sessions > 0 ? `${summary.total_hours_fished.toFixed(1)}h` : "—"}
            </span>
            <span className="font-mono text-mono-md text-on-surface-variant tabular-nums leading-none">
              {summary.closed_sessions} closed
            </span>
          </div>

          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
            <span className="font-headline text-label-sm text-on-surface-variant">
              Hours / Fish
            </span>
            <span className="font-mono text-mono-lg text-secondary tabular-nums leading-none">
              {summary.hours_per_fish != null ? `${summary.hours_per_fish.toFixed(1)}h` : "—"}
            </span>
            <span className="font-mono text-mono-md text-on-surface-variant tabular-nums leading-none">
              Closed trips
            </span>
          </div>

          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
            <span className="font-headline text-label-sm text-on-surface-variant">Blank Rate</span>
            <span className="font-mono text-mono-lg text-on-surface tabular-nums leading-none">
              {summary.blank_rate_pct != null ? `${summary.blank_rate_pct.toFixed(1)}%` : "—"}
            </span>
            <span className="font-mono text-mono-md text-on-surface-variant tabular-nums leading-none">
              {summary.blank_sessions} of {summary.closed_sessions} closed
            </span>
          </div>

          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
            <span className="font-headline text-label-sm text-on-surface-variant">
              Personal Best
            </span>
            <span className="font-mono text-mono-lg text-warning tabular-nums leading-none">
              {summary.personal_best_grams > 0
                ? formatWeight(summary.personal_best_grams, weightUnit, false)
                : "—"}
            </span>
            <span className="font-body text-label-sm text-on-surface-variant truncate">
              {latestPb ? `${latestPb.lake_name} • ${latestPb.carp_type}` : "No PB yet"}
            </span>
          </div>

          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
            <span className="font-headline text-label-sm text-on-surface-variant">Avg Weight</span>
            <span className="font-mono text-mono-lg text-primary tabular-nums leading-none">
              {summary.average_weight_grams > 0
                ? formatWeight(summary.average_weight_grams, weightUnit, false)
                : "—"}
            </span>
            <span className="font-mono text-mono-md text-on-surface-variant tabular-nums leading-none">
              Across {summary.total_catches} fish
            </span>
          </div>
        </div>

        {/* Option B Open-Sessions Exclusion Notice */}
        {openNotice && (
          <p
            data-testid="open-sessions-notice"
            className="rounded-sm bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm font-body text-label-sm text-on-surface-variant"
          >
            {openNotice}
          </p>
        )}
      </section>

      {/* Segmented 3-Tab Logbook Charts */}
      <section aria-labelledby="charts-heading" className="flex flex-col gap-gutter-md">
        <div className="flex items-center justify-between gap-gutter-sm">
          <h2 id="charts-heading" className="font-headline text-title-md text-on-surface">
            Logbook Charts
          </h2>
          <span className="font-mono text-mono-md text-secondary tabular-nums">
            {summary.total_catches} {summary.total_catches === 1 ? "Catch" : "Catches"}
          </span>
        </div>

        <div
          role="tablist"
          aria-label="Chart categories"
          className="grid grid-cols-3 gap-gutter-xs p-gutter-xs rounded bg-surface-container-low border border-outline-variant"
        >
          {CHART_GROUP_TABS.map((tab) => {
            const isSelected = chartTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`chart-tab-${tab.id}`}
                aria-selected={isSelected}
                aria-controls={`chart-panel-${tab.id}`}
                onClick={() => setChartTab(tab.id)}
                className={`min-h-touch-min px-gutter-xs py-gutter-xs rounded-sm border font-headline text-label-sm leading-tight transition-colors duration-100 active:scale-[0.98] ${
                  isSelected
                    ? "bg-primary text-on-primary border-primary"
                    : "text-on-surface-variant border-transparent hover:text-on-surface"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {chartTab === "overview" && (
          <div
            role="tabpanel"
            id="chart-panel-overview"
            aria-labelledby="chart-tab-overview"
            className="flex flex-col gap-gutter-md"
          >
            <SonarSplitBar
              mirrorCount={summary.mirror_count}
              commonCount={summary.common_count}
              weightGramsList={snapshot.weight_grams_list}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="pb_progression"
              chartData={{ points: snapshot.pb_progression }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="hourly_bites"
              chartData={{ buckets: snapshot.hourly_bites_uk }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="weight_distribution"
              chartData={{ weights_grams: snapshot.weight_grams_list }}
              weightUnit={weightUnit}
            />
          </div>
        )}

        {chartTab === "swims" && (
          <div
            role="tabpanel"
            id="chart-panel-swims"
            aria-labelledby="chart-tab-swims"
            className="flex flex-col gap-gutter-md"
          >
            <ChartRenderer
              chartKind="swim_efficiency"
              chartData={{ items: snapshot.swim_efficiency }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="rod_breakdown"
              chartData={{ items: snapshot.rod_breakdown }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="bait_leaderboard"
              chartData={{ items: snapshot.bait_leaderboard }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="rig_leaderboard"
              chartData={{ items: snapshot.rig_leaderboard }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="bait_rig_heatmap"
              chartData={{ cells: snapshot.bait_rig_matrix }}
              weightUnit={weightUnit}
            />
          </div>
        )}

        {chartTab === "conditions" && (
          <div
            role="tabpanel"
            id="chart-panel-conditions"
            aria-labelledby="chart-tab-conditions"
            className="flex flex-col gap-gutter-md"
          >
            <ChartRenderer
              chartKind="pressure_trend"
              chartData={{ items: snapshot.pressure_trend_breakdown }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="wind_direction"
              chartData={{ items: snapshot.wind_direction_breakdown }}
              weightUnit={weightUnit}
            />
            <ChartRenderer
              chartKind="moon_phase"
              chartData={{ items: snapshot.moon_phase_breakdown }}
              weightUnit={weightUnit}
            />
          </div>
        )}
      </section>
    </div>
  );
}
