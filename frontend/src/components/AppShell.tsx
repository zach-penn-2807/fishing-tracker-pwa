import { APP_TABS, useApp, type AppTabId } from "../context/AppContext";
import { ConditionsTab } from "../tabs/ConditionsTab";
import { ExploreTab } from "../tabs/ExploreTab";
import { LogTab } from "../tabs/LogTab";
import { SessionsTab } from "../tabs/SessionsTab";
import { formatDuration, formatWeight } from "../utils/formatting";
import { OfflineQueueSheet } from "./OfflineQueueSheet";
import {
  PixelIcon,
  getMoonPhaseIconName,
  type PixelIconName,
} from "./icons/PixelIcons";

function getEnvBadgeStyle(
  isDemoMode: boolean,
  isTestMode: boolean,
): { icon: PixelIconName; label: string; colorClass: string } {
  if (isDemoMode) {
    return { icon: "env-demo", label: "DEMO", colorClass: "text-secondary" };
  }
  if (isTestMode) {
    return { icon: "env-test", label: "TEST", colorClass: "text-warning" };
  }
  return { icon: "env-live", label: "LIVE", colorClass: "text-success" };
}

function formatHeaderWeather(
  pressureHpa: number | null,
  windDirection: string | null,
  windSpeedMph: number | null,
): string | null {
  const parts: string[] = [];
  if (pressureHpa != null && Number.isFinite(pressureHpa)) {
    parts.push(`${Math.round(pressureHpa)} hPa`);
  }
  if (windSpeedMph != null && Number.isFinite(windSpeedMph)) {
    const dir = windDirection?.trim() ? `${windDirection.trim()} ` : "";
    parts.push(`${dir}${Math.round(windSpeedMph)} mph`);
  }
  return parts.length > 0 ? parts.join(" • ") : null;
}

const TAB_PHASE_ROADMAP: Record<
  AppTabId,
  { readonly heading: string; readonly summary: string; readonly phaseNote: string }
> = {
  log: {
    heading: "Bankside Catch Logger",
    summary: "Quick-entry carp species, rod, weight pad, swim moves, and offline sync queue.",
    phaseNote: "Scheduled for Phase 15",
  },
  sessions: {
    heading: "Session Logbook",
    summary: "Paginated session history, swim timeline ledger, inline edits, and full-screen photo lightbox.",
    phaseNote: "Scheduled for Phase 16",
  },
  explore: {
    heading: "Explore & Analytics",
    summary: "Ask Your Logbook (NLQ), Effort KPIs, Emerald Sonar charts, Compare A vs. B, Compound Filter, and PB Gallery.",
    phaseNote: "Scheduled for Phases 17–18",
  },
  conditions: {
    heading: "Conditions & Spawning Radar",
    summary: "-7 to +7 day UK weather, barometric pressure trend, spawning score, and offline lunar astronomy.",
    phaseNote: "Scheduled for Phase 16",
  },
  more: {
    heading: "Lakes, Backup & Dev Tools",
    summary: "Lake coordinates, weather backfill, environment switcher, v2.1 JSON transfer wizard, and Owner Access.",
    phaseNote: "Scheduled for Phase 19",
  },
};

export function AppShell() {
  const {
    bootstrap,
    activeTab,
    setActiveTab,
    weightUnit,
    setWeightUnit,
    isOnline,
    queuedCount,
    openQueueSheet,
    syncToast,
    dismissSyncToast,
    effectiveActiveSession,
    localMoon,
    headerWeather,
  } = useApp();

  if (!bootstrap) {
    return null;
  }

  const envBadge = getEnvBadgeStyle(bootstrap.is_demo_mode, bootstrap.is_test_mode);
  const currentTabMeta =
    APP_TABS.find((item) => item.id === activeTab) ?? APP_TABS[0]!;
  const weatherLabel =
    isOnline && headerWeather
      ? formatHeaderWeather(
          headerWeather.airPressureHpa,
          headerWeather.windDirection,
          headerWeather.windSpeedMph,
        )
      : null;

  const activeSession = bootstrap.active_session;
  const tabPlaceholder = TAB_PHASE_ROADMAP[activeTab];

  return (
    <div className="min-h-dvh w-full bg-surface text-on-surface flex justify-center">
      <div className="w-full max-w-[430px] min-h-dvh bg-surface sm:border-x sm:border-outline-variant/60 flex flex-col">
        {/* Pinned Safe-Area Top Status Strip */}
        <div className="sticky top-0 z-20 bg-surface-container-lowest pt-safe-top">
          <header
            data-testid="top-status-strip"
            className="w-full bg-surface-container-lowest sonar-grid-bg border-b border-outline px-page-margin py-gutter-md flex flex-col gap-gutter-sm"
          >
            {/* Row 1: Environment + Connection + Queue + Global Unit Toggle */}
            <div className="flex items-center justify-between gap-gutter-xs">
              <div className="flex items-center gap-gutter-xs flex-wrap">
                <span
                  data-testid="env-badge"
                  role="status"
                  className={`inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm uppercase ${envBadge.colorClass}`}
                >
                  <PixelIcon name={envBadge.icon} size={14} />
                  <span>{envBadge.label}</span>
                </span>

                <span
                  data-testid="connection-badge"
                  role="status"
                  className={`inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm ${
                    isOnline ? "text-success" : "text-offline"
                  }`}
                >
                  <PixelIcon
                    name={isOnline ? "status-ready" : "status-offline"}
                    size={14}
                  />
                  <span>{isOnline ? "Ready" : "Offline"}</span>
                </span>

                {queuedCount > 0 && (
                  <button
                    type="button"
                    data-testid="queue-badge"
                    onClick={openQueueSheet}
                    aria-label={`${queuedCount} queued offline items — open queue`}
                    className="inline-flex items-center px-gutter-sm py-gutter-xs rounded-sm bg-offline text-on-offline font-label text-label-sm active:scale-[0.98] transition-transform duration-100"
                  >
                    {queuedCount} queued
                  </button>
                )}
              </div>

              <div
                role="group"
                aria-label="Weight unit"
                className="inline-flex items-center rounded-sm bg-surface-container border border-outline-variant p-[3px] gap-[2px] shrink-0"
              >
                <button
                  type="button"
                  aria-pressed={weightUnit === "lb"}
                  onClick={() => setWeightUnit("lb")}
                  className={`min-h-[34px] px-gutter-sm rounded-[6px] font-label text-label-sm transition-colors duration-100 active:scale-[0.98] ${
                    weightUnit === "lb"
                      ? "bg-primary text-on-primary"
                      : "text-on-surface-variant"
                  }`}
                >
                  lb/oz
                </button>
                <button
                  type="button"
                  aria-pressed={weightUnit === "kg"}
                  onClick={() => setWeightUnit("kg")}
                  className={`min-h-[34px] px-gutter-sm rounded-[6px] font-label text-label-sm transition-colors duration-100 active:scale-[0.98] ${
                    weightUnit === "kg"
                      ? "bg-primary text-on-primary"
                      : "text-on-surface-variant"
                  }`}
                >
                  kg
                </button>
              </div>
            </div>

            {/* Row 2: Contextual Screen Title + Live UK Weather (when online/configured) + Offline Moon % */}
            <div className="flex items-center justify-between gap-gutter-sm">
              <div className="min-w-0 flex flex-col">
                <h1 className="font-headline text-headline-lg text-on-surface truncate">
                  {currentTabMeta.label}
                </h1>
                {activeTab === "log" && effectiveActiveSession && (
                  <p className="font-mono text-mono-md text-secondary tabular-nums truncate">
                    {effectiveActiveSession.lake_name}
                    {effectiveActiveSession.swim_name
                      ? ` / ${effectiveActiveSession.swim_name}`
                      : ""}
                    {` • ${formatDuration(effectiveActiveSession.start_time)}`}
                  </p>
                )}
              </div>

              <div className="flex items-center gap-gutter-sm shrink-0">
                {weatherLabel && (
                  <span
                    data-testid="header-weather"
                    className="font-mono text-mono-md text-secondary tabular-nums"
                  >
                    {weatherLabel}
                  </span>
                )}

                <span
                  data-testid="header-moon"
                  className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant text-tertiary font-mono text-mono-md tabular-nums shrink-0"
                  title={`${localMoon.illumination_pct.toFixed(1)}% (${localMoon.phase_name})`}
                >
                  <PixelIcon
                    name={getMoonPhaseIconName(localMoon.phase_name)}
                    size={14}
                  />
                  <span>{localMoon.illumination_pct.toFixed(1)}%</span>
                </span>
              </div>
            </div>
          </header>
        </div>

        {/* Reconnect Sync Toast Banner */}
        {syncToast && (
          <div
            role="status"
            aria-live="polite"
            data-testid="sync-toast"
            className={`mx-page-margin mt-gutter-sm rounded bg-surface-container-high border ${
              syncToast.tone === "warning" ? "border-offline" : "border-success"
            } px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm`}
          >
            <div className="flex items-center gap-gutter-sm min-w-0">
              <PixelIcon
                name={syncToast.tone === "warning" ? "status-offline" : "status-sync"}
                size={16}
              />
              <span
                className={`font-body text-label-sm ${
                  syncToast.tone === "warning" ? "text-offline" : "text-success"
                }`}
              >
                {syncToast.message}
              </span>
            </div>
            <div className="flex items-center gap-gutter-xs shrink-0">
              {syncToast.hasFailedItems && (
                <button
                  type="button"
                  onClick={openQueueSheet}
                  className="min-h-[36px] px-gutter-sm rounded-sm bg-offline text-on-offline font-label text-label-sm"
                >
                  Review
                </button>
              )}
              <button
                type="button"
                aria-label="Dismiss sync notice"
                onClick={dismissSyncToast}
                className="min-w-[36px] min-h-[36px] rounded-sm bg-surface-container border border-outline-variant text-on-surface flex items-center justify-center"
              >
                <PixelIcon name="ui-close" size={14} />
              </button>
            </div>
          </div>
        )}

        {/* Main Scrollable Content Region */}
        <main
          id="main-content"
          className="flex-1 px-page-margin py-gutter-lg flex flex-col gap-gutter-md"
        >
          {activeTab === "log" ? (
            <LogTab />
          ) : activeTab === "sessions" ? (
            <SessionsTab />
          ) : activeTab === "explore" ? (
            <ExploreTab />
          ) : activeTab === "conditions" ? (
            <ConditionsTab />
          ) : (
            <>
              <section className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md">
                <div className="flex items-center justify-between gap-gutter-sm">
                  <div className="flex items-center gap-gutter-sm">
                    <PixelIcon name={currentTabMeta.icon} size={24} />
                    <h2 className="font-headline text-headline-md text-on-surface">
                      {tabPlaceholder.heading}
                    </h2>
                  </div>
                  <span className="px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm text-secondary shrink-0">
                    {tabPlaceholder.phaseNote}
                  </span>
                </div>

                <p className="font-body text-body-md text-on-surface-variant">
                  {tabPlaceholder.summary}
                </p>

                <div className="grid grid-cols-2 gap-gutter-sm pt-gutter-xs border-t border-outline-variant">
                  <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm text-on-surface-variant uppercase">
                      Environment
                    </span>
                    <span className="font-mono text-mono-lg text-primary tabular-nums">
                      {bootstrap.environment_label}
                    </span>
                  </div>
                  <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm text-on-surface-variant uppercase">
                      Known Lakes
                    </span>
                    <span className="font-mono text-mono-lg text-secondary tabular-nums">
                      {bootstrap.tackle.lakes.length}
                    </span>
                  </div>
                  <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm text-on-surface-variant uppercase">
                      Active Session
                    </span>
                    <span className="font-body text-body-md text-on-surface truncate">
                      {activeSession ? activeSession.lake_name : "Idle"}
                    </span>
                  </div>
                  <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm text-on-surface-variant uppercase">
                      Unit Preview
                    </span>
                    <span
                      data-testid="unit-preview"
                      className="font-mono text-mono-md text-on-surface tabular-nums"
                    >
                      {formatWeight(14175, weightUnit, false)}
                    </span>
                  </div>
                </div>
              </section>

              <section className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-md flex flex-col gap-gutter-xs">
                <h2 className="font-headline text-title-md text-on-surface">
                  Hydrated Telemetry &amp; Storage
                </h2>
                <p className="font-body text-label-sm text-on-surface-variant">
                  Storage: <span className="text-on-surface">{bootstrap.status.storage}</span>
                </p>
                <p className="font-body text-label-sm text-on-surface-variant">
                  Media: <span className="text-on-surface">{bootstrap.status.media}</span>
                </p>
                <p className="font-body text-label-sm text-on-surface-variant">
                  AI Explore: <span className="text-on-surface">{bootstrap.status.nlq}</span>
                </p>
              </section>
            </>
          )}
        </main>

        {/* Pinned Safe-Area Bottom 5-Tab Navigation */}
        <div className="sticky bottom-0 z-20 bg-surface-container-lowest pb-safe-bottom">
          <nav
            aria-label="Primary"
            className="w-full h-nav-height bg-surface-container-lowest border-t border-outline grid grid-cols-5 items-stretch"
          >
            {APP_TABS.map((tab) => {
              const isActive = tab.id === activeTab;
              return (
                <button
                  key={tab.id}
                  type="button"
                  data-tab={tab.id}
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => setActiveTab(tab.id)}
                  className={`min-h-touch-min flex flex-col items-center justify-center gap-gutter-xs transition-colors duration-100 active:scale-[0.98] ${
                    isActive
                      ? "text-primary"
                      : "text-on-surface-variant opacity-80"
                  }`}
                >
                  <PixelIcon name={tab.icon} size={24} />
                  <span className="font-label text-label-sm">{tab.label}</span>
                </button>
              );
            })}
          </nav>
        </div>

        <OfflineQueueSheet />
      </div>
    </div>
  );
}
