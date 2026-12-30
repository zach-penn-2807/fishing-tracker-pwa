import { useState } from "react";
import { APP_TABS, useApp } from "../context/AppContext";
import { ConditionsTab } from "../tabs/ConditionsTab";
import { ExploreTab } from "../tabs/ExploreTab";
import { LogTab } from "../tabs/LogTab";
import { MoreTab } from "../tabs/MoreTab";
import { SessionsTab } from "../tabs/SessionsTab";
import { formatDuration } from "../utils/formatting";
import { OfflineQueueSheet } from "./OfflineQueueSheet";
import {
  PixelIcon,
  getMoonPhaseIconName,
  type PixelIconName,
} from "./icons/PixelIcons";

export const DEMO_WELCOME_DISMISSED_KEY = "carp_radar_demo_welcome_dismissed_v1";

function readDemoWelcomeDismissed(): boolean {
  try {
    return window.sessionStorage.getItem(DEMO_WELCOME_DISMISSED_KEY) === "1";
  } catch {
    return false;
  }
}

function writeDemoWelcomeDismissed(): void {
  try {
    window.sessionStorage.setItem(DEMO_WELCOME_DISMISSED_KEY, "1");
  } catch {
    // Ignore storage restrictions in private browsing modes.
  }
}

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
    trackDemoEvent,
  } = useApp();

  const [demoWelcomeDismissed, setDemoWelcomeDismissed] = useState<boolean>(
    readDemoWelcomeDismissed,
  );

  if (!bootstrap) {
    return null;
  }

  const handleDismissDemoWelcome = () => {
    setDemoWelcomeDismissed(true);
    writeDemoWelcomeDismissed();
  };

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

        {/* First-Visit Dismissible Portfolio Demo Welcome Callout */}
        {bootstrap.is_demo_mode && !demoWelcomeDismissed && (
          <section
            role="region"
            aria-label="Portfolio Demo guide"
            data-testid="demo-welcome-banner"
            className="mx-page-margin mt-gutter-sm rounded-lg bg-surface-container border border-secondary px-gutter-md py-gutter-sm flex flex-col gap-gutter-xs"
          >
            <div className="flex items-center justify-between gap-gutter-sm">
              <div className="flex items-center gap-gutter-xs min-w-0">
                <PixelIcon name="env-demo" size={14} />
                <span className="font-headline text-label-md text-secondary uppercase truncate">
                  Portfolio Demo Sandbox
                </span>
              </div>
              <button
                type="button"
                aria-label="Dismiss demo welcome"
                onClick={handleDismissDemoWelcome}
                className="min-w-[36px] min-h-[36px] rounded-sm bg-surface-container-low border border-outline-variant text-on-surface flex items-center justify-center shrink-0 active:scale-[0.98] transition-transform duration-100"
              >
                <PixelIcon name="ui-close" size={14} />
              </button>
            </div>
            <p className="font-body text-label-sm text-on-surface-variant text-pretty">
              Pre-seeded isolated sandbox (~10 trips). Try 3 live Gemini AI queries + 5 instant
              presets, live weather &amp; spawning radar, or attach up to 5 test photos.
            </p>
            <div className="flex items-center gap-gutter-xs flex-wrap pt-[2px]">
              {(["sessions", "explore", "conditions"] as const).map((tabId) => {
                const meta = APP_TABS.find((item) => item.id === tabId)!;
                return (
                  <button
                    key={tabId}
                    type="button"
                    data-testid={`demo-quick-${tabId}`}
                    onClick={() => {
                      trackDemoEvent("banner_quick_jump", `banner:${tabId}`);
                      setActiveTab(tabId);
                    }}
                    className="min-h-[32px] px-gutter-sm rounded-sm bg-surface-container-low border border-outline text-primary font-label text-label-sm inline-flex items-center gap-gutter-xs active:scale-[0.98] transition-transform duration-100"
                  >
                    <PixelIcon name={meta.icon} size={12} />
                    <span>{meta.label}</span>
                  </button>
                );
              })}
            </div>
          </section>
        )}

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
            <MoreTab />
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
