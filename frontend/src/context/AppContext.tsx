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
} from "../api/client";
import type { PixelIconName } from "../components/icons/PixelIcons";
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

export interface AppContextValue {
  readonly bootstrap: BootstrapResponse | null;
  readonly isLoading: boolean;
  readonly bootstrapError: string | null;
  readonly refreshBootstrap: () => Promise<void>;
  readonly activeTab: AppTabId;
  readonly setActiveTab: (tab: AppTabId) => void;
  readonly weightUnit: WeightUnit;
  readonly setWeightUnit: (unit: WeightUnit) => void;
  readonly isOnline: boolean;
  readonly queuedCount: number;
  readonly setQueuedCount: (count: number) => void;
  readonly localMoon: MoonDetails;
  readonly headerWeather: HeaderWeatherSnapshot | null;
  readonly rememberViewedLake: (lake: string) => void;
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
  const [activeTab, setActiveTabState] = useState<AppTabId>(() =>
    resolveTabFromPath(window.location.pathname),
  );
  const [weightUnit, setWeightUnitState] = useState<WeightUnit>(() =>
    normalizeWeightUnit(safeStorageGet(WEIGHT_UNIT_STORAGE_KEY) ?? DEFAULT_WEIGHT_UNIT),
  );
  const [isOnline, setIsOnline] = useState<boolean>(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true,
  );
  const [queuedCount, setQueuedCount] = useState<number>(0);
  const [localMoon, setLocalMoon] = useState<MoonDetails>(() => calculateMoonDetails());
  const [headerWeather, setHeaderWeather] = useState<HeaderWeatherSnapshot | null>(null);
  const [lastViewedLake, setLastViewedLake] = useState<string | null>(() =>
    safeStorageGet(LAST_LAKE_STORAGE_KEY),
  );

  const bootstrapReqIdRef = useRef(0);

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
    } catch (err) {
      if (reqId !== bootstrapReqIdRef.current) {
        return;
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
  }, []);

  useEffect(() => {
    void refreshBootstrap();
  }, [refreshBootstrap]);

  // Auto-transition to Owner Lock Screen if a 90-day session cookie expires mid-use.
  useEffect(() => {
    return onUnauthorizedResponse(() => {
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
    const handleOnline = () => setIsOnline(true);
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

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

  // Lazy non-blocking header weather hydration:
  // active_session.lake_name -> lastViewedLake -> first configured lake.
  // Silently clears/omits when locked, offline, unconfigured, or unreachable.
  useEffect(() => {
    if (!bootstrap || bootstrap.is_locked || !isOnline) {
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
    isOnline,
    lastViewedLake,
  ]);

  const value = useMemo<AppContextValue>(
    () => ({
      bootstrap,
      isLoading,
      bootstrapError,
      refreshBootstrap,
      activeTab,
      setActiveTab,
      weightUnit,
      setWeightUnit,
      isOnline,
      queuedCount,
      setQueuedCount,
      localMoon,
      headerWeather,
      rememberViewedLake,
    }),
    [
      bootstrap,
      isLoading,
      bootstrapError,
      refreshBootstrap,
      activeTab,
      setActiveTab,
      weightUnit,
      setWeightUnit,
      isOnline,
      queuedCount,
      localMoon,
      headerWeather,
      rememberViewedLake,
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
