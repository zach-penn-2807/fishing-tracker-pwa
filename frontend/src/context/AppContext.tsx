import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  apiClient,
  onUnauthorizedResponse,
  toApiError,
  type BootstrapResponse,
  type OfflineSyncResponseDTO,
} from "../api/client";
import type { PixelIconName } from "../components/icons/PixelIcons";
import {
  buildColdBootOfflineBootstrap,
  clearOfflineContextCache,
  deriveEffectiveOfflineSession,
  formatSyncToastMessage,
  loadOfflineContext,
  loadOfflineMeta,
  loadOfflineQueue,
  removeClearableEvents,
  saveOfflineContext,
  saveOfflineMeta,
  saveOfflineQueue,
  type DerivedOfflineSession,
  type OfflineQueueEvent,
} from "../offline/queueStore";
import { registerCarpRadarServiceWorker } from "../offline/registerSw";
import {
  DemoTelemetryTracker,
  syncTelemetryOptOutFromUrl,
  type DemoTelemetryEventType,
  type DemoTelemetryTarget,
} from "../utils/telemetry";
import {
  DEFAULT_WEIGHT_UNIT,
  normalizeWeightUnit,
  type WeightUnit,
} from "../utils/formatting";
import { calculateMoonDetails, type MoonDetails } from "../utils/lunar";

export const WEIGHT_UNIT_STORAGE_KEY = "carp_radar_weight_unit";
export const LAST_LAKE_STORAGE_KEY = "carp_radar_last_lake";

export type AppTabId = "log" | "sessions" | "explore" | "conditions" | "more";

export interface AppTabMeta {
  readonly id: AppTabId;
  readonly label: string;
  readonly path: string;
  readonly icon: PixelIconName;
}

export const APP_TABS: readonly AppTabMeta[] = [
  { id: "log", label: "Log", path: "/", icon: "nav-log" },
  { id: "sessions", label: "Sessions", path: "/sessions", icon: "nav-sessions" },
  { id: "explore", label: "Explore", path: "/explore", icon: "nav-explore" },
  { id: "conditions", label: "Conditions", path: "/conditions", icon: "nav-conditions" },
  { id: "more", label: "More", path: "/more", icon: "nav-more" },
] as const;

export interface HeaderWeatherSnapshot {
  readonly lake: string;
  readonly airPressureHpa: number | null;
  readonly windDirection: string | null;
  readonly windSpeedMph: number | null;
}

export interface SyncToastState {
  readonly message: string;
  readonly tone: "success" | "warning";
  readonly hasFailedItems: boolean;
}

export interface AppContextValue {
  readonly bootstrap: BootstrapResponse | null;
  readonly isLoading: boolean;
  readonly bootstrapError: string | null;
  readonly isColdOfflineBoot: boolean;
  readonly refreshBootstrap: () => Promise<void>;
  readonly activeTab: AppTabId;
  readonly setActiveTab: (tab: AppTabId) => void;
  readonly weightUnit: WeightUnit;
  readonly setWeightUnit: (unit: WeightUnit) => void;
  readonly isOnline: boolean;
  readonly queuedCount: number;
  readonly setQueuedCount: (count: number) => void;
  readonly offlineQueue: readonly OfflineQueueEvent[];
  readonly failedSyncReasons: Readonly<Record<string, string>>;
  readonly isSyncing: boolean;
  readonly enqueueOfflineEvent: (event: OfflineQueueEvent) => void;
  readonly removeQueuedEvent: (eventId: string) => void;
  readonly syncNow: () => Promise<OfflineSyncResponseDTO | null>;
  readonly syncToast: SyncToastState | null;
  readonly dismissSyncToast: () => void;
  readonly isQueueSheetOpen: boolean;
  readonly openQueueSheet: () => void;
  readonly closeQueueSheet: () => void;
  readonly effectiveActiveSession: DerivedOfflineSession | null;
  readonly sessionDataVersion: number;
  readonly notifySessionChanged: () => void;
  readonly localMoon: MoonDetails;
  readonly headerWeather: HeaderWeatherSnapshot | null;
  readonly rememberViewedLake: (lake: string) => void;
  readonly trackDemoEvent: (
    eventType: DemoTelemetryEventType,
    target: DemoTelemetryTarget,
  ) => void;
}

const AppContext = createContext<AppContextValue | null>(null);

function safeStorageGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeStorageSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota/private-mode restrictions.
  }
}

export function resolveTabFromPath(pathname: string): AppTabId {
  const clean = pathname.trim().toLowerCase();
  if (clean === "/sessions" || clean.startsWith("/sessions/")) {
    return "sessions";
  }
  if (clean === "/explore" || clean.startsWith("/explore/")) {
    return "explore";
  }
  if (clean === "/conditions" || clean.startsWith("/conditions/")) {
    return "conditions";
  }
  if (clean === "/more" || clean.startsWith("/more/")) {
    return "more";
  }
  return "log";
}

function getTabPath(tab: AppTabId): string {
  return APP_TABS.find((item) => item.id === tab)?.path ?? "/";
}

function getTabLabel(tab: AppTabId): string {
  return APP_TABS.find((item) => item.id === tab)?.label ?? "Log";
}

export function AppProvider({ children }: { readonly children: ReactNode }) {
  const [bootstrap, setBootstrap] = useState<BootstrapResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [isColdOfflineBoot, setIsColdOfflineBoot] = useState<boolean>(false);
  const [activeTab, setActiveTabState] = useState<AppTabId>(() =>
    resolveTabFromPath(window.location.pathname),
  );
  const [weightUnit, setWeightUnitState] = useState<WeightUnit>(() =>
    normalizeWeightUnit(safeStorageGet(WEIGHT_UNIT_STORAGE_KEY) ?? DEFAULT_WEIGHT_UNIT),
  );
  const [isOnline, setIsOnline] = useState<boolean>(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true,
  );
  const [offlineQueue, setOfflineQueue] = useState<OfflineQueueEvent[]>(() =>
    loadOfflineQueue(),
  );
  const [manualQueuedCountOverride, setManualQueuedCountOverride] = useState<number | null>(null);
  const [failedSyncReasons, setFailedSyncReasons] = useState<Record<string, string>>({});
  const [isSyncing, setIsSyncing] = useState<boolean>(false);
  const [syncToast, setSyncToast] = useState<SyncToastState | null>(null);
  const [isQueueSheetOpen, setIsQueueSheetOpen] = useState<boolean>(false);
  const [sessionDataVersion, setSessionDataVersion] = useState<number>(0);
  const [localMoon, setLocalMoon] = useState<MoonDetails>(() => calculateMoonDetails());
  const [headerWeather, setHeaderWeather] = useState<HeaderWeatherSnapshot | null>(null);
  const [lastViewedLake, setLastViewedLake] = useState<string | null>(() =>
    safeStorageGet(LAST_LAKE_STORAGE_KEY),
  );

  const bootstrapReqIdRef = useRef(0);
  const isSyncingRef = useRef(false);
  const autoSyncAttemptedKeyRef = useRef<string>("");
  const weightUnitRef = useRef<WeightUnit>(weightUnit);
  weightUnitRef.current = weightUnit;
  const offlineQueueRef = useRef<OfflineQueueEvent[]>(offlineQueue);
  offlineQueueRef.current = offlineQueue;
  const bootstrapRef = useRef<BootstrapResponse | null>(bootstrap);
  bootstrapRef.current = bootstrap;
  const telemetryTrackerRef = useRef<DemoTelemetryTracker | null>(null);
  const optOutSyncedRef = useRef<boolean>(false);

  // Sync ?notrack=1 / ?notrack=0 before the first /api/bootstrap request.
  if (!optOutSyncedRef.current) {
    optOutSyncedRef.current = true;
    syncTelemetryOptOutFromUrl();
  }

  const trackDemoEvent = useCallback(
    (eventType: DemoTelemetryEventType, target: DemoTelemetryTarget) => {
      telemetryTrackerRef.current?.track(eventType, target);
    },
    [],
  );

  const notifySessionChanged = useCallback(() => {
    setSessionDataVersion((prev) => prev + 1);
  }, []);

  const refreshOfflineContext = useCallback(async (unit: WeightUnit) => {
    try {
      const { data, error } = await apiClient.GET("/api/offline/context", {
        params: { query: { primary_unit: unit } },
      });
      if (error || !data) {
        return;
      }
      if (data.enabled && data.context) {
        saveOfflineContext(data.context);
      }
    } catch {
      // Non-blocking background snapshot cache.
    }
  }, []);

  const refreshBootstrap = useCallback(async () => {
    const reqId = ++bootstrapReqIdRef.current;
    setBootstrapError(null);
    try {
      const { data, error, response } = await apiClient.GET("/api/bootstrap");
      if (reqId !== bootstrapReqIdRef.current) {
        return;
      }
      if (error || !data) {
        throw toApiError(response, error);
      }
      setBootstrap(data);
      setIsColdOfflineBoot(false);

      if (data.is_locked || data.is_demo_mode) {
        clearOfflineContextCache();
      } else {
        saveOfflineMeta({
          is_test_mode: data.is_test_mode,
          environment_label: data.environment_label,
          saved_at: new Date().toISOString(),
        });
        void refreshOfflineContext(weightUnitRef.current);
      }
    } catch (err) {
      if (reqId !== bootstrapReqIdRef.current) {
        return;
      }
      // Offline cold-boot fallback: only if a cached Live/Test snapshot exists.
      // Never bypass Owner Lock Screen (locked state clears cached snapshot).
      const currentlyOffline =
        typeof navigator !== "undefined" && navigator.onLine === false;
      const isNetworkFailure = !(err instanceof Error && err.name === "ApiError");
      if (currentlyOffline || isNetworkFailure) {
        const cachedSnapshot = loadOfflineContext();
        if (cachedSnapshot) {
          const cachedMeta = loadOfflineMeta();
          setBootstrap(buildColdBootOfflineBootstrap(cachedSnapshot, cachedMeta));
          setIsColdOfflineBoot(true);
          setBootstrapError(null);
          return;
        }
      }

      const msg =
        err instanceof Error && err.message
          ? err.message
          : "Unable to reach Carp Radar server.";
      setBootstrapError(msg);
    } finally {
      if (reqId === bootstrapReqIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [refreshOfflineContext]);

  useEffect(() => {
    void refreshBootstrap();
  }, [refreshBootstrap]);

  // Register root Service Worker strictly in authenticated non-Demo modes.
  useEffect(() => {
    if (!bootstrap || isColdOfflineBoot) {
      return;
    }
    void registerCarpRadarServiceWorker({
      isDemoMode: bootstrap.is_demo_mode,
      isLocked: bootstrap.is_locked,
    });
  }, [bootstrap, isColdOfflineBoot]);

  // Activate lightweight visibility/navigation beacon strictly in Public Demo Mode.
  useEffect(() => {
    if (!bootstrap || !bootstrap.is_demo_mode || bootstrap.is_locked) {
      if (telemetryTrackerRef.current) {
        telemetryTrackerRef.current.stop();
        telemetryTrackerRef.current = null;
      }
      return;
    }
    const tracker = new DemoTelemetryTracker();
    telemetryTrackerRef.current = tracker;
    tracker.start();
    return () => {
      tracker.stop();
      if (telemetryTrackerRef.current === tracker) {
        telemetryTrackerRef.current = null;
      }
    };
  }, [bootstrap?.is_demo_mode, bootstrap?.is_locked, Boolean(bootstrap)]);

  // Record active tab navigation when running in Public Demo Mode.
  useEffect(() => {
    if (!bootstrap?.is_demo_mode || bootstrap.is_locked) {
      return;
    }
    telemetryTrackerRef.current?.track("tab_view", activeTab);
  }, [activeTab, bootstrap?.is_demo_mode, bootstrap?.is_locked]);

  // Auto-transition to Owner Lock Screen if a 90-day session cookie expires mid-use.
  useEffect(() => {
    return onUnauthorizedResponse(() => {
      clearOfflineContextCache();
      void refreshBootstrap();
    });
  }, [refreshBootstrap]);

  // Browser back/forward tab sync
  useEffect(() => {
    const handlePopState = () => {
      setActiveTabState(resolveTabFromPath(window.location.pathname));
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  // Online/offline listeners
  useEffect(() => {
    const handleOnline = () => {
      setIsOnline(true);
      autoSyncAttemptedKeyRef.current = "";
      void refreshBootstrap();
    };
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [refreshBootstrap]);

  // Refresh local offline lunar phase periodically
  useEffect(() => {
    const intervalId = window.setInterval(() => {
      setLocalMoon(calculateMoonDetails());
    }, 15 * 60 * 1000);
    return () => window.clearInterval(intervalId);
  }, []);

  // Update page title on lock / tab transitions (WCAG 2.4.2)
  useEffect(() => {
    if (bootstrap?.is_locked) {
      document.title = "Unlock | Carp Radar";
    } else {
      document.title = `${getTabLabel(activeTab)} | Carp Radar`;
    }
  }, [activeTab, bootstrap?.is_locked]);

  const enqueueOfflineEvent = useCallback((event: OfflineQueueEvent) => {
    setOfflineQueue((prev) => {
      const next = [...prev, event];
      saveOfflineQueue(next);
      return next;
    });
    setManualQueuedCountOverride(null);
    autoSyncAttemptedKeyRef.current = "";
    notifySessionChanged();
  }, [notifySessionChanged]);

  const removeQueuedEvent = useCallback(
    (eventId: string) => {
      setOfflineQueue((prev) => {
        const next = prev.filter((item) => item.event_id !== eventId);
        saveOfflineQueue(next);
        return next;
      });
      setFailedSyncReasons((prev) => {
        if (!(eventId in prev)) {
          return prev;
        }
        const copy = { ...prev };
        delete copy[eventId];
        return copy;
      });
      setManualQueuedCountOverride(null);
      notifySessionChanged();
    },
    [notifySessionChanged],
  );

  const syncNow = useCallback(async (): Promise<OfflineSyncResponseDTO | null> => {
    const currentBootstrap = bootstrapRef.current;
    const currentQueue = offlineQueueRef.current;
    if (
      isSyncingRef.current ||
      !isOnline ||
      currentQueue.length === 0 ||
      !currentBootstrap ||
      currentBootstrap.is_demo_mode ||
      currentBootstrap.is_locked
    ) {
      return null;
    }

    isSyncingRef.current = true;
    setIsSyncing(true);
    try {
      const { data, error, response } = await apiClient.POST("/api/offline/sync", {
        body: { events: [...currentQueue] },
      });
      if (error || !data) {
        throw toApiError(response, error);
      }

      const remaining = removeClearableEvents(
        offlineQueueRef.current,
        data.clearable_event_ids,
      );
      setOfflineQueue(remaining);
      saveOfflineQueue(remaining);

      const nextReasons: Record<string, string> = {};
      for (const failedItem of data.failed) {
        nextReasons[failedItem.event_id] = failedItem.reason;
      }
      setFailedSyncReasons(nextReasons);

      const toastMsg = formatSyncToastMessage(data, weightUnitRef.current);
      if (toastMsg) {
        setSyncToast({
          message: toastMsg,
          tone: data.failed_count > 0 ? "warning" : "success",
          hasFailedItems: data.failed_count > 0,
        });
      }

      await refreshBootstrap();
      notifySessionChanged();
      return data;
    } catch (err) {
      const msg =
        err instanceof Error && err.message
          ? err.message
          : "Offline sync failed — items remain safely queued.";
      setSyncToast({
        message: msg,
        tone: "warning",
        hasFailedItems: true,
      });
      return null;
    } finally {
      isSyncingRef.current = false;
      setIsSyncing(false);
    }
  }, [isOnline, notifySessionChanged, refreshBootstrap]);

  // Automatic reconnect sync when online in authenticated Live/Test mode with queued items.
  useEffect(() => {
    if (
      !isOnline ||
      !bootstrap ||
      bootstrap.is_locked ||
      bootstrap.is_demo_mode ||
      isColdOfflineBoot ||
      offlineQueue.length === 0
    ) {
      return;
    }
    const queueSignature = offlineQueue.map((item) => item.event_id).join(",");
    if (autoSyncAttemptedKeyRef.current === queueSignature) {
      return;
    }
    autoSyncAttemptedKeyRef.current = queueSignature;
    void syncNow();
  }, [bootstrap, isColdOfflineBoot, isOnline, offlineQueue, syncNow]);

  // Mirror offline context whenever session mutations occur online in Live/Test mode.
  useEffect(() => {
    if (
      !isOnline ||
      !bootstrap ||
      bootstrap.is_locked ||
      bootstrap.is_demo_mode ||
      isColdOfflineBoot ||
      sessionDataVersion === 0
    ) {
      return;
    }
    void refreshOfflineContext(weightUnit);
  }, [bootstrap, isColdOfflineBoot, isOnline, refreshOfflineContext, sessionDataVersion, weightUnit]);

  const setActiveTab = useCallback((tab: AppTabId) => {
    setActiveTabState(tab);
    const targetPath = getTabPath(tab);
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  }, []);

  const setWeightUnit = useCallback((unit: WeightUnit) => {
    const normalized = normalizeWeightUnit(unit);
    setWeightUnitState(normalized);
    safeStorageSet(WEIGHT_UNIT_STORAGE_KEY, normalized);
  }, []);

  const rememberViewedLake = useCallback((lake: string) => {
    const trimmed = lake.trim();
    if (!trimmed) {
      return;
    }
    setLastViewedLake(trimmed);
    safeStorageSet(LAST_LAKE_STORAGE_KEY, trimmed);
  }, []);

  const setQueuedCount = useCallback((count: number) => {
    setManualQueuedCountOverride(count);
  }, []);

  const openQueueSheet = useCallback(() => setIsQueueSheetOpen(true), []);
  const closeQueueSheet = useCallback(() => setIsQueueSheetOpen(false), []);
  const dismissSyncToast = useCallback(() => setSyncToast(null), []);

  // Lazy non-blocking header weather hydration:
  // active_session.lake_name -> lastViewedLake -> first configured lake.
  // Silently clears/omits when locked, offline, unconfigured, or unreachable.
  useEffect(() => {
    if (!bootstrap || bootstrap.is_locked || !isOnline || isColdOfflineBoot) {
      setHeaderWeather(null);
      return;
    }

    let cancelled = false;

    async function loadHeaderWeather() {
      try {
        const lakesRes = await apiClient.GET("/api/conditions/lakes");
        if (cancelled || lakesRes.error || !lakesRes.data) {
          if (!cancelled) setHeaderWeather(null);
          return;
        }
        const configuredLakes = lakesRes.data.lakes.filter((item) => item.configured);
        if (configuredLakes.length === 0) {
          if (!cancelled) setHeaderWeather(null);
          return;
        }

        const activeLake = bootstrap?.active_session?.lake_name ?? null;
        const preferredCandidates = [activeLake, lastViewedLake].filter(
          (value): value is string => Boolean(value && value.trim()),
        );

        let targetLake: string | null = null;
        for (const candidate of preferredCandidates) {
          const match = configuredLakes.find(
            (item) => item.lake.toLowerCase() === candidate.trim().toLowerCase(),
          );
          if (match) {
            targetLake = match.lake;
            break;
          }
        }
        if (!targetLake) {
          targetLake = configuredLakes[0]?.lake ?? null;
        }
        if (!targetLake) {
          if (!cancelled) setHeaderWeather(null);
          return;
        }

        const condRes = await apiClient.GET("/api/conditions", {
          params: {
            query: { lake: targetLake, day_offset: 0 },
          },
        });
        if (cancelled || condRes.error || !condRes.data) {
          if (!cancelled) setHeaderWeather(null);
          return;
        }

        const report = condRes.data.report;
        if (
          !condRes.data.configured ||
          !report ||
          !report.weather_available ||
          (report.air_pressure_hpa == null && report.wind_speed_mph == null)
        ) {
          if (!cancelled) setHeaderWeather(null);
          return;
        }

        if (!cancelled) {
          setHeaderWeather({
            lake: condRes.data.lake,
            airPressureHpa: report.air_pressure_hpa ?? null,
            windDirection: report.wind_direction ?? null,
            windSpeedMph: report.wind_speed_mph ?? null,
          });
        }
      } catch {
        if (!cancelled) {
          setHeaderWeather(null);
        }
      }
    }

    void loadHeaderWeather();
    return () => {
      cancelled = true;
    };
  }, [
    bootstrap,
    bootstrap?.is_locked,
    bootstrap?.environment_label,
    bootstrap?.active_session?.lake_name,
    isColdOfflineBoot,
    isOnline,
    lastViewedLake,
    sessionDataVersion,
  ]);

  const effectiveActiveSession = useMemo(
    () =>
      deriveEffectiveOfflineSession(
        bootstrap?.active_session,
        bootstrap?.is_demo_mode ? [] : offlineQueue,
      ),
    [bootstrap?.active_session, bootstrap?.is_demo_mode, offlineQueue],
  );

  const queuedCount = manualQueuedCountOverride ?? (bootstrap?.is_demo_mode ? 0 : offlineQueue.length);

  const value = useMemo<AppContextValue>(
    () => ({
      bootstrap,
      isLoading,
      bootstrapError,
      isColdOfflineBoot,
      refreshBootstrap,
      activeTab,
      setActiveTab,
      weightUnit,
      setWeightUnit,
      isOnline,
      queuedCount,
      setQueuedCount,
      offlineQueue,
      failedSyncReasons,
      isSyncing,
      enqueueOfflineEvent,
      removeQueuedEvent,
      syncNow,
      syncToast,
      dismissSyncToast,
      isQueueSheetOpen,
      openQueueSheet,
      closeQueueSheet,
      effectiveActiveSession,
      sessionDataVersion,
      notifySessionChanged,
      localMoon,
      headerWeather,
      rememberViewedLake,
      trackDemoEvent,
    }),
    [
      bootstrap,
      isLoading,
      bootstrapError,
      isColdOfflineBoot,
      refreshBootstrap,
      activeTab,
      setActiveTab,
      weightUnit,
      setWeightUnit,
      isOnline,
      queuedCount,
      setQueuedCount,
      offlineQueue,
      failedSyncReasons,
      isSyncing,
      enqueueOfflineEvent,
      removeQueuedEvent,
      syncNow,
      syncToast,
      dismissSyncToast,
      isQueueSheetOpen,
      openQueueSheet,
      closeQueueSheet,
      effectiveActiveSession,
      sessionDataVersion,
      notifySessionChanged,
      localMoon,
      headerWeather,
      rememberViewedLake,
      trackDemoEvent,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error("useApp must be used inside an <AppProvider>.");
  }
  return ctx;
}
