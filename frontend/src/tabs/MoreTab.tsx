import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  apiClient,
  extractErrorMessage,
  parseRetryAfter,
  toApiError,
  type BackfillReportDTO,
  type ConditionsLakeOption,
  type DevToolsStatusDTO,
  type EnvMode,
  type OwnerUnlockResponse,
} from "../api/client";
import { AddLakeCoordsSheet } from "../components/AddLakeCoordsSheet";
import { PixelIcon } from "../components/icons/PixelIcons";
import { useApp } from "../context/AppContext";
import {
  clearOfflineContextCache,
  loadCachedConditionsLakes,
  saveCachedConditionsLakes,
} from "../offline/queueStore";
import { TransferWizard } from "./more/TransferWizard";
import {
  computeBackfillStats,
  formatApproxCoords,
  formatLockoutCountdown,
} from "./more/moreUtils";

type AccordionId = "env" | "transfer" | "owner";

interface CoordsSheetTarget {
  readonly lakeName: string;
  readonly lockLakeName: boolean;
  readonly latitude: number | null;
  readonly longitude: number | null;
}

/**
 * Tab 5: `More` — Lake Locations & Weather Backfill front-and-center, plus collapsible
 * accordions for Environment & Sandbox, v2.0/v2.1 JSON Export/Import Wizard, and Owner Access.
 */
export function MoreTab() {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    offlineQueue,
    openQueueSheet,
    refreshBootstrap,
    notifySessionChanged,
    sessionDataVersion,
  } = useApp();

  const isOffline = !isOnline || isColdOfflineBoot;
  const isDemoMode = Boolean(bootstrap?.is_demo_mode);
  const requireOwnerAuth = Boolean(bootstrap?.require_owner_auth);
  const publicDemoEnabled = Boolean(bootstrap?.public_demo_enabled);
  const ownerUnlockConfigured = Boolean(bootstrap?.owner_unlock_configured);

  const [lakes, setLakes] = useState<ConditionsLakeOption[]>([]);
  const [devStatus, setDevStatus] = useState<DevToolsStatusDTO | null>(null);
  const [isLoadingLakes, setIsLoadingLakes] = useState<boolean>(true);
  const [isLoadingStatus, setIsLoadingStatus] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Lake Coords Sheet & two-step delete
  const [coordsTarget, setCoordsTarget] = useState<CoordsSheetTarget | null>(null);
  const [lakeNotice, setLakeNotice] = useState<string | null>(null);
  const [lakeError, setLakeError] = useState<string | null>(null);
  const [deleteArmedLake, setDeleteArmedLake] = useState<string | null>(null);
  const [isDeletingLake, setIsDeletingLake] = useState<boolean>(false);

  // Weather backfill state
  const [isBackfilling, setIsBackfilling] = useState<boolean>(false);
  const [backfillReport, setBackfillReport] = useState<BackfillReportDTO | null>(null);
  const [backfillError, setBackfillError] = useState<string | null>(null);

  // Accordions (all collapsed by default)
  const [openAccordions, setOpenAccordions] = useState<Record<AccordionId, boolean>>({
    env: false,
    transfer: false,
    owner: false,
  });

  // Environment & Sandbox state
  const [isSwitchingEnv, setIsSwitchingEnv] = useState<boolean>(false);
  const [isMutatingSandbox, setIsMutatingSandbox] = useState<boolean>(false);
  const [clearArmed, setClearArmed] = useState<boolean>(false);
  const [envNotice, setEnvNotice] = useState<string | null>(null);
  const [envError, setEnvError] = useState<string | null>(null);

  // Owner Access state
  const [passphrase, setPassphrase] = useState<string>("");
  const [showPassphrase, setShowPassphrase] = useState<boolean>(false);
  const [isUnlocking, setIsUnlocking] = useState<boolean>(false);
  const [isLocking, setIsLocking] = useState<boolean>(false);
  const [ownerError, setOwnerError] = useState<string | null>(null);
  const [ownerNotice, setOwnerNotice] = useState<string | null>(null);
  const [lockoutRemaining, setLockoutRemaining] = useState<number>(0);

  const reqIdRef = useRef(0);

  useEffect(() => {
    if (lockoutRemaining <= 0) {
      return;
    }
    const timer = window.setInterval(() => {
      setLockoutRemaining((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [lockoutRemaining]);

  const fallbackLakesFromBootstrap = useCallback((): ConditionsLakeOption[] => {
    const names = bootstrap?.tackle.lakes ?? [];
    return names.map((name) => ({
      lake: name,
      configured: false,
      latitude: null,
      longitude: null,
    }));
  }, [bootstrap?.tackle.lakes]);

  const loadMoreData = useCallback(async () => {
    const reqId = ++reqIdRef.current;
    setLoadError(null);

    if (isOffline) {
      const cached = !isDemoMode ? loadCachedConditionsLakes() : null;
      setLakes(cached && cached.length > 0 ? cached : fallbackLakesFromBootstrap());
      setDevStatus(null);
      setIsLoadingLakes(false);
      setIsLoadingStatus(false);
      return;
    }

    setIsLoadingLakes(true);
    setIsLoadingStatus(true);
    try {
      const [lakesRes, statusRes] = await Promise.all([
        apiClient.GET("/api/conditions/lakes"),
        apiClient.GET("/api/dev-tools/status"),
      ]);
      if (reqId !== reqIdRef.current) {
        return;
      }

      if (lakesRes.data && !lakesRes.error) {
        setLakes(lakesRes.data.lakes);
        if (!isDemoMode) {
          saveCachedConditionsLakes(lakesRes.data.lakes);
        }
      } else if (lakesRes.error) {
        const cached = !isDemoMode ? loadCachedConditionsLakes() : null;
        setLakes(cached && cached.length > 0 ? cached : fallbackLakesFromBootstrap());
      }

      if (statusRes.data) {
        setDevStatus(statusRes.data);
      } else {
        setLoadError(
          toApiError(statusRes.response, statusRes.error).message,
        );
      }
    } catch (err) {
      if (reqId !== reqIdRef.current) {
        return;
      }
      const cached = !isDemoMode ? loadCachedConditionsLakes() : null;
      setLakes(cached && cached.length > 0 ? cached : fallbackLakesFromBootstrap());
      setLoadError(
        err instanceof Error ? err.message : "Failed to load More tab settings.",
      );
    } finally {
      if (reqId === reqIdRef.current) {
        setIsLoadingLakes(false);
        setIsLoadingStatus(false);
      }
    }
  }, [fallbackLakesFromBootstrap, isDemoMode, isOffline]);

  useEffect(() => {
    void loadMoreData();
  }, [loadMoreData, sessionDataVersion, bootstrap?.environment_label]);

  const toggleAccordion = (id: AccordionId) => {
    setOpenAccordions((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const knownLakes = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    for (const raw of [...lakes.map((l) => l.lake), ...(bootstrap?.tackle.lakes ?? [])]) {
      const clean = raw.trim();
      if (!clean) continue;
      const key = clean.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        list.push(clean);
      }
    }
    return list.sort((a, b) => a.localeCompare(b));
  }, [bootstrap?.tackle.lakes, lakes]);

  const allSwims = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    const byLake = bootstrap?.tackle.swims_by_lake ?? {};
    for (const swims of Object.values(byLake)) {
      for (const raw of swims) {
        const clean = raw.trim();
        if (!clean) continue;
        const key = clean.toLowerCase();
        if (!seen.has(key)) {
          seen.add(key);
          list.push(clean);
        }
      }
    }
    return list.sort((a, b) => a.localeCompare(b));
  }, [bootstrap?.tackle.swims_by_lake]);

  const capabilities = devStatus?.capabilities ?? {
    can_switch_environment: !isDemoMode,
    can_mutate_sandbox: Boolean(isDemoMode || bootstrap?.is_test_mode),
    can_run_weather_backfill: !isDemoMode,
    can_import: !isDemoMode,
  };

  const environmentLabel =
    devStatus?.environment_label ?? bootstrap?.environment_label ?? "Live";
  const isTestMode = devStatus?.is_test_mode ?? Boolean(bootstrap?.is_test_mode);
  const envBadgeColorClass = isDemoMode
    ? "text-secondary"
    : isTestMode
      ? "text-warning"
      : "text-success";

  const backfillStats = computeBackfillStats(
    devStatus?.catch_count ?? 0,
    devStatus?.missing_weather_count ?? 0,
  );
  const hasQueuedOfflineItems = offlineQueue.length > 0;
  const isOwnerLockedOut = lockoutRemaining > 0;

  async function handleConfirmRemoveLake(lakeName: string) {
    if (isDeletingLake || isOffline) {
      return;
    }
    setLakeError(null);
    setLakeNotice(null);
    setIsDeletingLake(true);
    try {
      const { error, response } = await apiClient.DELETE("/api/lakes/locations/{lake}", {
        params: { path: { lake: lakeName } },
      });
      if (error) {
        throw toApiError(response, error);
      }
      setDeleteArmedLake(null);
      setLakeNotice(`Removed coordinates for ${lakeName}.`);
      notifySessionChanged();
      await loadMoreData();
    } catch (err) {
      setLakeError(
        err instanceof Error ? err.message : `Failed to remove coordinates for ${lakeName}.`,
      );
    } finally {
      setIsDeletingLake(false);
    }
  }

  async function handleBackfillWeather() {
    if (isBackfilling || isOffline || !capabilities.can_run_weather_backfill) {
      return;
    }
    setBackfillError(null);
    setBackfillReport(null);
    setIsBackfilling(true);
    try {
      const { data, error, response } = await apiClient.POST(
        "/api/dev-tools/weather/backfill",
      );
      if (error || !data) {
        throw toApiError(response, error);
      }
      setBackfillReport(data);
      notifySessionChanged();
      await loadMoreData();
    } catch (err) {
      setBackfillError(
        err instanceof Error ? err.message : "Weather backfill failed.",
      );
    } finally {
      setIsBackfilling(false);
    }
  }

  async function handleSwitchEnvironment(targetMode: EnvMode) {
    if (
      isSwitchingEnv ||
      isOffline ||
      !capabilities.can_switch_environment ||
      hasQueuedOfflineItems
    ) {
      return;
    }
    if ((targetMode === "test" && isTestMode) || (targetMode === "live" && !isTestMode)) {
      return;
    }
    setEnvError(null);
    setEnvNotice(null);
    setClearArmed(false);
    setIsSwitchingEnv(true);
    try {
      const { data, error, response } = await apiClient.POST(
        "/api/dev-tools/environment",
        { body: { mode: targetMode } },
      );
      if (error || !data) {
        throw toApiError(response, error);
      }
      clearOfflineContextCache();
      setDevStatus(data.status);
      setEnvNotice(data.message);
      await refreshBootstrap();
      notifySessionChanged();
      await loadMoreData();
    } catch (err) {
      setEnvError(
        err instanceof Error ? err.message : "Failed to switch environment.",
      );
    } finally {
      setIsSwitchingEnv(false);
    }
  }

  async function handleSeedSandbox() {
    if (isMutatingSandbox || isOffline || !capabilities.can_mutate_sandbox) {
      return;
    }
    setEnvError(null);
    setEnvNotice(null);
    setClearArmed(false);
    setIsMutatingSandbox(true);
    try {
      const { data, error, response } = await apiClient.POST(
        "/api/dev-tools/sandbox/seed",
      );
      if (error || !data) {
        throw toApiError(response, error);
      }
      clearOfflineContextCache();
      setDevStatus(data.status);
      setEnvNotice(data.message);
      await refreshBootstrap();
      notifySessionChanged();
      await loadMoreData();
    } catch (err) {
      setEnvError(err instanceof Error ? err.message : "Failed to seed sandbox data.");
    } finally {
      setIsMutatingSandbox(false);
    }
  }

  async function handleConfirmClearSandbox() {
    if (isMutatingSandbox || isOffline || !capabilities.can_mutate_sandbox) {
      return;
    }
    setEnvError(null);
    setEnvNotice(null);
    setIsMutatingSandbox(true);
    try {
      const { data, error, response } = await apiClient.POST(
        "/api/dev-tools/sandbox/clear",
      );
      if (error || !data) {
        throw toApiError(response, error);
      }
      clearOfflineContextCache();
      setClearArmed(false);
      setDevStatus(data.status);
      setEnvNotice(data.message);
      await refreshBootstrap();
      notifySessionChanged();
      await loadMoreData();
    } catch (err) {
      setEnvError(err instanceof Error ? err.message : "Failed to clear sandbox data.");
    } finally {
      setIsMutatingSandbox(false);
    }
  }

  async function handleTransferImported() {
    clearOfflineContextCache();
    await refreshBootstrap();
    notifySessionChanged();
    await loadMoreData();
  }

  async function handleOwnerUnlock(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isUnlocking || isOwnerLockedOut || isOffline || !ownerUnlockConfigured) {
      return;
    }
    if (!passphrase.trim()) {
      setOwnerError("Enter your owner passphrase to unlock Live Mode.");
      return;
    }
    setOwnerError(null);
    setOwnerNotice(null);
    setIsUnlocking(true);
    try {
      const { data, error, response } = await apiClient.POST("/api/auth/unlock", {
        body: { passphrase },
      });
      if (response.ok && data?.success) {
        setPassphrase("");
        setLockoutRemaining(0);
        setOwnerNotice(data.message || "Live Mode unlocked.");
        clearOfflineContextCache();
        await refreshBootstrap();
        notifySessionChanged();
        return;
      }

      const payload = (error ?? data) as OwnerUnlockResponse | undefined;
      const retrySeconds = Math.max(
        payload?.lockout?.remaining_seconds ?? 0,
        parseRetryAfter(response) ?? 0,
      );
      if (response.status === 429 && retrySeconds > 0) {
        setLockoutRemaining(retrySeconds);
      }
      setOwnerError(
        extractErrorMessage(payload, "Incorrect passphrase. Please try again."),
      );
    } catch {
      setOwnerError("Could not reach the server. Check your signal and try again.");
    } finally {
      setIsUnlocking(false);
    }
  }

  async function handleOwnerLock() {
    if (isLocking || isOffline) {
      return;
    }
    setOwnerError(null);
    setOwnerNotice(null);
    setIsLocking(true);
    try {
      const { data, error, response } = await apiClient.POST("/api/auth/lock");
      if (error || !data) {
        throw toApiError(response, error);
      }
      clearOfflineContextCache();
      setOwnerNotice(data.message);
      await refreshBootstrap();
      notifySessionChanged();
    } catch (err) {
      setOwnerError(err instanceof Error ? err.message : "Failed to lock Live Mode.");
    } finally {
      setIsLocking(false);
    }
  }

  return (
    <div data-testid="more-tab" className="flex flex-col gap-gutter-md">
      {isOffline && (
        <div
          data-testid="more-offline-banner"
          role="status"
          className="rounded-lg bg-surface-container-low border border-offline px-gutter-md py-gutter-sm flex items-center gap-gutter-sm"
        >
          <PixelIcon name="status-offline" size={18} />
          <div className="flex flex-col">
            <span className="font-label text-label-md text-offline uppercase">
              Offline — Bankside Tools Paused
            </span>
            <span className="font-body text-label-sm text-on-surface-variant">
              Showing cached lakes read-only. Reconnect to edit coords, backfill, export, or
              manage environments.
            </span>
          </div>
        </div>
      )}

      {loadError && !isOffline && (
        <div
          role="alert"
          className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm"
        >
          <span className="font-body text-label-sm text-danger">{loadError}</span>
          <button
            type="button"
            onClick={() => void loadMoreData()}
            className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm text-on-surface shrink-0"
          >
            Retry
          </button>
        </div>
      )}

      {/* FRONT-AND-CENTER: Lake Locations & Weather Backfill */}
      <section
        aria-label="Lake Locations and Weather Backfill"
        className="bg-surface-container-low border border-outline rounded-lg p-gutter-lg flex flex-col gap-gutter-md"
      >
        <div className="flex items-center justify-between gap-gutter-sm">
          <div className="flex items-center gap-gutter-sm min-w-0">
            <div className="w-10 h-10 rounded-sm bg-surface-container border border-outline-variant flex items-center justify-center shrink-0">
              <PixelIcon name="lake-pin" size={22} />
            </div>
            <div className="flex flex-col min-w-0">
              <h2 className="font-headline text-headline-md text-on-surface">
                Lake Locations
              </h2>
              <span className="font-body text-label-sm text-on-surface-variant">
                Privacy-safe ~1.1 km general coordinates
              </span>
            </div>
          </div>

          <button
            type="button"
            disabled={isOffline}
            onClick={() =>
              setCoordsTarget({
                lakeName: "",
                lockLakeName: false,
                latitude: null,
                longitude: null,
              })
            }
            className="min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md uppercase shrink-0 active:scale-[0.98] disabled:opacity-50"
          >
            + Add Lake
          </button>
        </div>

        {lakeNotice && (
          <p
            role="status"
            className="rounded bg-surface-container-lowest border border-success px-gutter-md py-gutter-sm font-body text-label-sm text-success"
          >
            {lakeNotice}
          </p>
        )}

        {lakeError && (
          <p
            role="alert"
            className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
          >
            {lakeError}
          </p>
        )}

        {/* Lakes List */}
        {isLoadingLakes && lakes.length === 0 ? (
          <div className="flex flex-col gap-gutter-sm animate-pulse" aria-busy="true">
            <div className="h-16 rounded bg-surface-container border border-outline-variant" />
            <div className="h-16 rounded bg-surface-container border border-outline-variant" />
          </div>
        ) : lakes.length === 0 ? (
          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md text-center">
            <p className="font-body text-label-sm text-on-surface-variant">
              No lakes configured yet. Tap + Add Lake to enable automatic weather and lunar
              data.
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-gutter-sm">
            {lakes.map((item) => {
              const isArmed = deleteArmedLake === item.lake;
              return (
                <div
                  key={item.lake}
                  data-testid={`lake-row-${item.lake}`}
                  className="bg-surface-container border border-outline-variant rounded p-gutter-md flex flex-col gap-gutter-sm"
                >
                  <div className="flex items-start justify-between gap-gutter-sm">
                    <div className="flex flex-col min-w-0">
                      <span className="font-title text-title-md text-on-surface truncate">
                        {item.lake}
                      </span>
                      {item.configured &&
                      item.latitude != null &&
                      item.longitude != null ? (
                        <span className="font-mono text-mono-md text-secondary tabular-nums">
                          {formatApproxCoords(item.latitude, item.longitude)}
                        </span>
                      ) : (
                        <span className="font-body text-label-sm text-warning">
                          Missing approximate coordinates
                        </span>
                      )}
                    </div>

                    <span
                      className={`px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-high border border-outline-variant font-label text-label-sm shrink-0 ${
                        item.configured ? "text-success" : "text-warning"
                      }`}
                    >
                      {item.configured ? "Saved" : "No coords"}
                    </span>
                  </div>

                  {item.configured ? (
                    isArmed ? (
                      <div className="grid grid-cols-2 gap-gutter-sm">
                        <button
                          type="button"
                          disabled={isDeletingLake}
                          onClick={() => setDeleteArmedLake(null)}
                          className="min-h-touch-min px-gutter-sm rounded-sm bg-surface-container-lowest border border-outline-variant font-label text-label-sm text-on-surface uppercase"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          disabled={isDeletingLake || isOffline}
                          onClick={() => void handleConfirmRemoveLake(item.lake)}
                          className="min-h-touch-min px-gutter-sm rounded-sm bg-danger text-on-danger font-label text-label-sm uppercase active:scale-[0.98] disabled:opacity-50"
                        >
                          {isDeletingLake ? "Removing..." : "Confirm Remove"}
                        </button>
                      </div>
                    ) : (
                      <div className="grid grid-cols-2 gap-gutter-sm">
                        <button
                          type="button"
                          disabled={isOffline}
                          onClick={() =>
                            setCoordsTarget({
                              lakeName: item.lake,
                              lockLakeName: true,
                              latitude: item.latitude ?? null,
                              longitude: item.longitude ?? null,
                            })
                          }
                          className="min-h-touch-min px-gutter-sm rounded-sm bg-surface-container-high border border-outline-variant text-secondary font-label text-label-sm uppercase flex items-center justify-center gap-gutter-xs disabled:opacity-50"
                        >
                          <PixelIcon name="ui-edit" size={14} />
                          <span>Edit</span>
                        </button>
                        <button
                          type="button"
                          disabled={isOffline}
                          onClick={() => setDeleteArmedLake(item.lake)}
                          className="min-h-touch-min px-gutter-sm rounded-sm bg-surface-container-lowest border border-danger text-danger font-label text-label-sm uppercase flex items-center justify-center gap-gutter-xs disabled:opacity-50"
                        >
                          <PixelIcon name="ui-trash" size={14} />
                          <span>Remove</span>
                        </button>
                      </div>
                    )
                  ) : (
                    <button
                      type="button"
                      disabled={isOffline}
                      onClick={() =>
                        setCoordsTarget({
                          lakeName: item.lake,
                          lockLakeName: true,
                          latitude: null,
                          longitude: null,
                        })
                      }
                      className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container-high border border-outline text-secondary font-label text-label-sm uppercase disabled:opacity-50"
                    >
                      Add Coords
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Weather Backfill Panel (Honest Catch Telemetry) */}
        <div
          data-testid="weather-backfill-panel"
          className="bg-surface-container-lowest border border-outline-variant rounded p-gutter-md flex flex-col gap-gutter-sm"
        >
          <div className="flex items-center justify-between gap-gutter-sm">
            <span className="font-label text-label-md text-on-surface">
              Weather Backfill
            </span>
            <span
              data-testid="backfill-readout"
              className="font-mono text-mono-md text-secondary tabular-nums"
            >
              {isOffline
                ? "Offline"
                : isLoadingStatus && !devStatus
                  ? "Loading..."
                  : backfillStats.totalCatches === 0
                    ? "No catches yet"
                    : `${backfillStats.enrichedCount} / ${backfillStats.totalCatches} catches`}
            </span>
          </div>

          <div className="w-full h-2 rounded-full bg-surface-container border border-outline-variant overflow-hidden">
            <div
              className="h-full bg-secondary transition-all duration-150"
              style={{ width: `${backfillStats.percentEnriched}%` }}
            />
          </div>

          {!capabilities.can_run_weather_backfill && !isOffline && (
            <p className="font-body text-label-sm text-on-surface-variant">
              Bulk weather backfill is locked in Demo Mode (demo catches are pre-seeded, and
              newly logged catches fetch live weather automatically).
            </p>
          )}

          {backfillError && (
            <p
              role="alert"
              className="rounded bg-surface-container border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
            >
              {backfillError}
            </p>
          )}

          {backfillReport && (
            <div
              data-testid="backfill-report"
              role="status"
              className={`rounded border p-gutter-sm flex flex-col gap-gutter-xs ${
                backfillReport.failed_weather > 0
                  ? "bg-surface-container border-offline"
                  : "bg-surface-container border-success"
              }`}
            >
              <p
                className={`font-body text-label-sm ${
                  backfillReport.failed_weather > 0 ? "text-offline" : "text-success"
                }`}
              >
                {backfillReport.summary}
              </p>

              {backfillReport.unconfigured_lakes.length > 0 && (
                <div className="flex flex-wrap gap-gutter-xs pt-gutter-xs">
                  {backfillReport.unconfigured_lakes.map((lakeName) => (
                    <button
                      key={lakeName}
                      type="button"
                      onClick={() =>
                        setCoordsTarget({
                          lakeName,
                          lockLakeName: true,
                          latitude: null,
                          longitude: null,
                        })
                      }
                      className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container-high border border-warning text-warning font-label text-label-sm"
                    >
                      Add Coords: {lakeName}
                    </button>
                  ))}
                </div>
              )}

              {backfillReport.failed_weather > 0 && (
                <button
                  type="button"
                  disabled={isBackfilling || isOffline}
                  onClick={() => void handleBackfillWeather()}
                  className="mt-gutter-xs min-h-touch-min px-gutter-md rounded-sm bg-surface-container-lowest border border-offline text-offline font-label text-label-sm uppercase"
                >
                  Retry {backfillReport.failed_weather} Remaining
                </button>
              )}
            </div>
          )}

          <button
            type="button"
            disabled={
              isOffline ||
              isBackfilling ||
              !capabilities.can_run_weather_backfill ||
              backfillStats.missingCount === 0
            }
            onClick={() => void handleBackfillWeather()}
            className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container-high border border-outline text-secondary font-label text-label-md flex items-center justify-center gap-gutter-sm active:scale-[0.98] disabled:opacity-50"
          >
            <PixelIcon name="status-sync" size={16} />
            <span>
              {isBackfilling
                ? "Backfilling Weather..."
                : !capabilities.can_run_weather_backfill
                  ? "Backfill Locked (Demo)"
                  : backfillStats.missingCount === 0
                    ? "All Catches Enriched"
                    : `Backfill Missing Weather (${backfillStats.missingCount})`}
            </span>
          </button>
        </div>
      </section>

      {/* Section Heading: Advanced & Dev Tools */}
      <div className="flex items-center justify-between pt-gutter-xs">
        <h2 className="font-headline text-headline-md text-on-surface">
          Advanced &amp; Dev Tools
        </h2>
        <span className="font-label text-label-sm text-on-surface-variant">
          Accordions
        </span>
      </div>

      {/* ACCORDION 1: Environment & Sandbox (Collapsed by Default) */}
      <section
        aria-label="Environment and Sandbox"
        className="bg-surface-container-low border border-outline-variant rounded-lg overflow-hidden"
      >
        <button
          type="button"
          aria-expanded={openAccordions.env}
          aria-controls="acc-env-body"
          onClick={() => toggleAccordion("env")}
          className="w-full min-h-touch-min px-gutter-lg py-gutter-md flex items-center justify-between gap-gutter-sm text-left"
        >
          <div className="flex items-center gap-gutter-sm">
            <PixelIcon name="env-test" size={20} />
            <span className="font-title text-title-md text-on-surface">
              Environment &amp; Sandbox
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm shrink-0">
            <span
              className={`px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm uppercase ${envBadgeColorClass}`}
            >
              {environmentLabel}
            </span>
            <PixelIcon
              name="ui-chevron-down"
              size={16}
              className={openAccordions.env ? "rotate-180 transition-transform" : "transition-transform"}
            />
          </div>
        </button>

        {openAccordions.env && (
          <div
            id="acc-env-body"
            data-testid="acc-env-body"
            className="px-gutter-lg pb-gutter-lg pt-gutter-sm border-t border-outline-variant flex flex-col gap-gutter-md"
          >
            {/* Secret-Free Telemetry Readout */}
            <div className="bg-surface-container-lowest border border-outline-variant rounded p-gutter-md flex flex-col gap-gutter-xs">
              <div className="flex items-center justify-between gap-gutter-sm">
                <span className="font-body text-label-sm text-on-surface-variant">Storage</span>
                <span className="font-body text-label-sm text-on-surface text-right">
                  {devStatus?.storage_status ?? bootstrap?.status.storage ?? "—"}
                </span>
              </div>
              <div className="flex items-center justify-between gap-gutter-sm">
                <span className="font-body text-label-sm text-on-surface-variant">Media</span>
                <span className="font-body text-label-sm text-on-surface text-right">
                  {devStatus?.media_status ?? bootstrap?.status.media ?? "—"}
                </span>
              </div>
              <div className="flex items-center justify-between gap-gutter-sm">
                <span className="font-body text-label-sm text-on-surface-variant">AI Explore</span>
                <span className="font-body text-label-sm text-on-surface text-right">
                  {devStatus?.nlq_status ?? bootstrap?.status.nlq ?? "—"}
                </span>
              </div>
              {devStatus && (
                <div className="grid grid-cols-2 gap-gutter-sm pt-gutter-xs mt-gutter-xs border-t border-outline-variant">
                  <div className="flex flex-col">
                    <span className="font-label text-label-sm text-on-surface-variant uppercase">
                      Sessions
                    </span>
                    <span className="font-mono text-mono-lg text-primary tabular-nums">
                      {devStatus.session_count}
                    </span>
                  </div>
                  <div className="flex flex-col">
                    <span className="font-label text-label-sm text-on-surface-variant uppercase">
                      Catches
                    </span>
                    <span className="font-mono text-mono-lg text-secondary tabular-nums">
                      {devStatus.catch_count}
                    </span>
                  </div>
                </div>
              )}
            </div>

            {envNotice && (
              <p
                role="status"
                className="rounded bg-surface-container-lowest border border-success px-gutter-md py-gutter-sm font-body text-label-sm text-success"
              >
                {envNotice}
              </p>
            )}

            {envError && (
              <p
                role="alert"
                className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
              >
                {envError}
              </p>
            )}

            {/* Demo Locked Showcase Banner */}
            {!capabilities.can_switch_environment && (
              <div
                data-testid="env-demo-locked-banner"
                className="bg-secondary-container border border-secondary rounded p-gutter-md flex items-start gap-gutter-sm"
              >
                <PixelIcon name="ui-lock" size={18} className="mt-[2px]" />
                <div className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-md text-secondary uppercase">
                    Portfolio Demo — Showcase Locked
                  </span>
                  <p className="font-body text-label-sm text-on-surface text-pretty">
                    Live/Test switching is locked in Public Demo Mode. You can safely seed or
                    clear your isolated visitor sandbox below.
                  </p>
                </div>
              </div>
            )}

            {/* Offline Queue Guard Blocking Live <-> Test Switch */}
            {capabilities.can_switch_environment && hasQueuedOfflineItems && (
              <div
                data-testid="env-queue-guard-banner"
                role="alert"
                className="bg-surface-container-lowest border border-offline rounded p-gutter-md flex flex-col gap-gutter-sm"
              >
                <span className="font-label text-label-md text-offline uppercase">
                  Pending Offline Queue ({offlineQueue.length})
                </span>
                <p className="font-body text-label-sm text-on-surface text-pretty">
                  Sync or clear your pending offline catches before switching between Live and
                  Test mode so catches always land in the right database.
                </p>
                <button
                  type="button"
                  onClick={openQueueSheet}
                  className="w-full min-h-touch-min px-gutter-md rounded-sm bg-offline text-on-offline font-label text-label-sm uppercase"
                >
                  Open Offline Queue
                </button>
              </div>
            )}

            {/* Live / Test Switcher */}
            <div className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-on-surface-variant">
                Active Environment
              </span>
              <div
                role="group"
                aria-label="Environment mode"
                className="grid grid-cols-2 gap-gutter-sm"
              >
                <button
                  type="button"
                  aria-pressed={!isDemoMode && !isTestMode}
                  disabled={
                    isOffline ||
                    isSwitchingEnv ||
                    !capabilities.can_switch_environment ||
                    hasQueuedOfflineItems
                  }
                  onClick={() => void handleSwitchEnvironment("live")}
                  className={`min-h-touch-min rounded-sm border font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50 ${
                    !isDemoMode && !isTestMode
                      ? "bg-primary text-on-primary border-primary"
                      : "bg-surface-container text-on-surface border-outline-variant"
                  }`}
                >
                  Live DB
                </button>
                <button
                  type="button"
                  aria-pressed={isDemoMode || isTestMode}
                  disabled={
                    isOffline ||
                    isSwitchingEnv ||
                    !capabilities.can_switch_environment ||
                    hasQueuedOfflineItems
                  }
                  onClick={() => void handleSwitchEnvironment("test")}
                  className={`min-h-touch-min rounded-sm border font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50 ${
                    isDemoMode || isTestMode
                      ? "bg-warning text-on-warning border-warning"
                      : "bg-surface-container text-on-surface border-outline-variant"
                  }`}
                >
                  Test Sandbox
                </button>
              </div>
            </div>

            {/* Safe Seed Control */}
            <button
              type="button"
              disabled={isOffline || isMutatingSandbox || !capabilities.can_mutate_sandbox}
              onClick={() => void handleSeedSandbox()}
              className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container-high border border-outline text-on-surface font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
            >
              {isMutatingSandbox
                ? "Working..."
                : isDemoMode
                  ? "Seed New Demo Data"
                  : "Seed Sandbox"}
            </button>

            {/* Clearly Separated Destructive Zone */}
            <div className="bg-surface-container-lowest border border-danger rounded p-gutter-md flex flex-col gap-gutter-sm">
              <div className="flex items-center justify-between gap-gutter-sm">
                <span className="font-label text-label-md text-danger uppercase">
                  Destructive Zone
                </span>
                <span className="font-body text-label-sm text-on-surface-variant">
                  {!capabilities.can_mutate_sandbox
                    ? "Disabled on Live DB"
                    : devStatus?.is_empty
                      ? "Sandbox empty"
                      : "Two-step confirm"}
                </span>
              </div>

              {clearArmed ? (
                <div className="grid grid-cols-2 gap-gutter-sm">
                  <button
                    type="button"
                    disabled={isMutatingSandbox}
                    onClick={() => setClearArmed(false)}
                    className="min-h-touch-min px-gutter-sm rounded-sm bg-surface-container border border-outline-variant text-on-surface font-label text-label-md uppercase"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={
                      isOffline ||
                      isMutatingSandbox ||
                      !capabilities.can_mutate_sandbox
                    }
                    onClick={() => void handleConfirmClearSandbox()}
                    className="min-h-touch-min px-gutter-sm rounded-sm bg-danger text-on-danger font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                  >
                    {isMutatingSandbox ? "Clearing..." : "Confirm Clear"}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={
                    isOffline ||
                    isMutatingSandbox ||
                    !capabilities.can_mutate_sandbox ||
                    Boolean(devStatus?.is_empty)
                  }
                  onClick={() => setClearArmed(true)}
                  className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-danger text-danger font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-45"
                >
                  Clear Sandbox
                </button>
              )}
            </div>
          </div>
        )}
      </section>

      {/* ACCORDION 2: JSON Export / Import Wizard (v2.0 / v2.1, Collapsed by Default) */}
      <section
        aria-label="JSON Export and Import Wizard"
        className="bg-surface-container-low border border-outline-variant rounded-lg overflow-hidden"
      >
        <button
          type="button"
          aria-expanded={openAccordions.transfer}
          aria-controls="acc-json-body"
          onClick={() => toggleAccordion("transfer")}
          className="w-full min-h-touch-min px-gutter-lg py-gutter-md flex items-center justify-between gap-gutter-sm text-left"
        >
          <div className="flex items-center gap-gutter-sm">
            <PixelIcon name="ui-download" size={20} />
            <span className="font-title text-title-md text-on-surface">
              JSON Export / Import
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm shrink-0">
            <span className="px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-mono text-mono-md text-secondary">
              v2.1
            </span>
            <PixelIcon
              name="ui-chevron-down"
              size={16}
              className={openAccordions.transfer ? "rotate-180 transition-transform" : "transition-transform"}
            />
          </div>
        </button>

        {openAccordions.transfer && (
          <div
            id="acc-json-body"
            data-testid="acc-json-body"
            className="px-gutter-lg pb-gutter-lg pt-gutter-sm border-t border-outline-variant"
          >
            <TransferWizard
              knownLakes={knownLakes}
              allSwims={allSwims}
              canImport={capabilities.can_import}
              isDemoMode={isDemoMode}
              environmentLabel={environmentLabel}
              isOffline={isOffline}
              onImported={handleTransferImported}
            />
          </div>
        )}
      </section>

      {/* ACCORDION 3: Owner Access (Collapsed by Default) */}
      <section
        aria-label="Owner Access"
        className="bg-surface-container-low border border-outline-variant rounded-lg overflow-hidden"
      >
        <button
          type="button"
          aria-expanded={openAccordions.owner}
          aria-controls="acc-owner-body"
          onClick={() => toggleAccordion("owner")}
          className="w-full min-h-touch-min px-gutter-lg py-gutter-md flex items-center justify-between gap-gutter-sm text-left"
        >
          <div className="flex items-center gap-gutter-sm">
            <PixelIcon name="ui-lock" size={20} />
            <span className="font-title text-title-md text-on-surface">Owner Access</span>
          </div>
          <div className="flex items-center gap-gutter-sm shrink-0">
            <span
              className={`px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm ${
                isDemoMode
                  ? ownerUnlockConfigured
                    ? "text-warning"
                    : "text-secondary"
                  : requireOwnerAuth || publicDemoEnabled
                    ? "text-success"
                    : "text-on-surface-variant"
              }`}
            >
              {isDemoMode
                ? ownerUnlockConfigured
                  ? "Locked"
                  : "Demo"
                : requireOwnerAuth || publicDemoEnabled
                  ? "Unlocked"
                  : "Open"}
            </span>
            <PixelIcon
              name="ui-chevron-down"
              size={16}
              className={openAccordions.owner ? "rotate-180 transition-transform" : "transition-transform"}
            />
          </div>
        </button>

        {openAccordions.owner && (
          <div
            id="acc-owner-body"
            data-testid="acc-owner-body"
            className="px-gutter-lg pb-gutter-lg pt-gutter-sm border-t border-outline-variant flex flex-col gap-gutter-md"
          >
            {ownerNotice && (
              <p
                role="status"
                className="rounded bg-surface-container-lowest border border-success px-gutter-md py-gutter-sm font-body text-label-sm text-success"
              >
                {ownerNotice}
              </p>
            )}

            {ownerError && (
              <p
                role="alert"
                className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
              >
                {ownerError}
              </p>
            )}

            {isDemoMode && !ownerUnlockConfigured ? (
              /* State 1: Zero-Secret Public Demo Deployment */
              <div
                data-testid="owner-zero-secret-demo"
                className="rounded bg-secondary-container border border-secondary p-gutter-md flex flex-col gap-gutter-xs"
              >
                <span className="font-label text-label-md text-secondary uppercase">
                  Portfolio Demo Deployment
                </span>
                <p className="font-body text-label-sm text-on-surface text-pretty">
                  Portfolio Demo Deployment — Live Mode is hosted on a separate private service
                  with zero production credentials stored on this server.
                </p>
              </div>
            ) : isDemoMode && ownerUnlockConfigured ? (
              /* State 2: Shared Demo with Owner Unlock */
              <form
                data-testid="owner-unlock-form"
                onSubmit={handleOwnerUnlock}
                noValidate
                className="flex flex-col gap-gutter-md"
              >
                <p className="font-body text-label-sm text-on-surface-variant">
                  Enter the owner passphrase to switch from the public Demo sandbox into Live
                  Mode.
                </p>

                {isOwnerLockedOut && (
                  <div
                    role="status"
                    aria-live="polite"
                    className="rounded bg-surface-container-lowest border border-danger p-gutter-md flex items-center justify-between gap-gutter-sm"
                  >
                    <span className="font-label text-label-sm text-danger uppercase">
                      Lockout Active
                    </span>
                    <span
                      data-testid="more-lockout-countdown"
                      className="font-mono text-mono-lg text-danger tabular-nums shrink-0"
                    >
                      {formatLockoutCountdown(lockoutRemaining)}
                    </span>
                  </div>
                )}

                <label className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-sm text-on-surface-variant">
                    Owner Passphrase
                  </span>
                  <div className="flex items-stretch gap-gutter-sm">
                    <input
                      type={showPassphrase ? "text" : "password"}
                      value={passphrase}
                      onChange={(e) => {
                        setPassphrase(e.target.value);
                        if (ownerError) setOwnerError(null);
                      }}
                      autoComplete="current-password"
                      disabled={isOffline || isUnlocking}
                      placeholder="Enter passphrase"
                      className="flex-1 min-h-touch-min rounded bg-surface-container-lowest border border-outline-variant px-gutter-md font-body text-body-md text-on-surface placeholder:text-on-surface-variant/60 disabled:opacity-50"
                    />
                    <button
                      type="button"
                      aria-pressed={showPassphrase}
                      onClick={() => setShowPassphrase((prev) => !prev)}
                      className="min-w-touch-min min-h-touch-min px-gutter-md rounded bg-surface-container border border-outline-variant text-secondary font-label text-label-sm uppercase"
                    >
                      {showPassphrase ? "Hide" : "Show"}
                    </button>
                  </div>
                </label>

                <button
                  type="submit"
                  disabled={isOffline || isUnlocking || isOwnerLockedOut}
                  className="w-full min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                >
                  {isUnlocking
                    ? "Unlocking..."
                    : isOwnerLockedOut
                      ? `Locked (${formatLockoutCountdown(lockoutRemaining)})`
                      : "Unlock Live Mode"}
                </button>
              </form>
            ) : requireOwnerAuth || publicDemoEnabled ? (
              /* State 3: Protected Unlocked Live / Test Mode */
              <div
                data-testid="owner-unlocked-panel"
                className="flex flex-col gap-gutter-sm"
              >
                <p className="font-body text-label-sm text-on-surface-variant text-pretty">
                  {requireOwnerAuth
                    ? "Live Mode is unlocked on this device. Locking signs out your browser and returns to the Owner Lock Screen."
                    : "Live Mode is unlocked on this device. Locking signs out your browser and returns to Portfolio Demo Mode."}
                </p>

                {hasQueuedOfflineItems && (
                  <p className="rounded bg-surface-container-lowest border border-offline px-gutter-md py-gutter-sm font-body text-label-sm text-offline">
                    You have {offlineQueue.length} pending offline item(s) saved safely on this
                    device. They will remain queued if you lock now.
                  </p>
                )}

                <button
                  type="button"
                  disabled={isOffline || isLocking}
                  onClick={() => void handleOwnerLock()}
                  className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-warning text-warning font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                >
                  {isLocking ? "Locking..." : "Lock Live Mode"}
                </button>
              </div>
            ) : (
              /* State 4: Local / Open Mode */
              <div
                data-testid="owner-local-open-panel"
                className="rounded bg-surface-container border border-outline-variant p-gutter-md"
              >
                <p className="font-body text-label-sm text-on-surface-variant text-pretty">
                  Owner Lock is inactive in open local mode. Set{" "}
                  <code className="font-mono text-secondary">APP_REQUIRE_OWNER_AUTH=true</code>{" "}
                  with a passphrase hash for protected remote deployments.
                </p>
              </div>
            )}
          </div>
        )}
      </section>

      <AddLakeCoordsSheet
        open={coordsTarget !== null}
        onClose={() => setCoordsTarget(null)}
        initialLakeName={coordsTarget?.lakeName ?? ""}
        lockLakeName={Boolean(coordsTarget?.lockLakeName)}
        initialLatitude={coordsTarget?.latitude ?? null}
        initialLongitude={coordsTarget?.longitude ?? null}
        onSaved={(saved) => {
          setLakeNotice(
            `Saved ${saved.lake} (${formatApproxCoords(saved.latitude, saved.longitude)}).`,
          );
          notifySessionChanged();
          void loadMoreData();
        }}
      />
    </div>
  );
}
