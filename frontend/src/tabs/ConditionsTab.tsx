import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiClient,
  toApiError,
  type ConditionsLakeOption,
  type ConditionsResponse,
  type LakeLocationDTO,
} from "../api/client";
import { AddLakeCoordsSheet } from "../components/AddLakeCoordsSheet";
import { PixelIcon, getMoonPhaseIconName } from "../components/icons/PixelIcons";
import { LAST_LAKE_STORAGE_KEY, useApp } from "../context/AppContext";
import {
  loadCachedConditionsLakes,
  saveCachedConditionsLakes,
} from "../offline/queueStore";
import {
  calculateMoonDetails,
  calculateMoonriseMoonset,
  formatLunarTimeUtc,
} from "../utils/lunar";

const MIN_OFFSET = -7;
const MAX_OFFSET = 7;
const SHORT_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const;
const SHORT_MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

function formatLocalDayLabel(dayOffset: number, baseNow: Date = new Date()): string {
  const target = new Date(baseNow.getTime() + dayOffset * 86_400_000);
  const dayName = SHORT_DAYS[target.getUTCDay()] ?? "";
  const dayNum = String(target.getUTCDate()).padStart(2, "0");
  const monthName = SHORT_MONTHS[target.getUTCMonth()] ?? "";
  const datePart = `${dayName} ${dayNum} ${monthName}`;
  if (dayOffset === 0) {
    return `Today (Now — ${datePart})`;
  }
  const sign = dayOffset > 0 ? "+" : "";
  const unit = Math.abs(dayOffset) === 1 ? "day" : "days";
  return `${sign}${dayOffset} ${unit} (${datePart})`;
}

function formatCoordsBadge(lat: number, lon: number): string {
  const latDir = lat >= 0 ? "N" : "S";
  const lonDir = lon >= 0 ? "E" : "W";
  return `${Math.abs(lat).toFixed(2)}° ${latDir}, ${Math.abs(lon).toFixed(2)}° ${lonDir} • ~1 km`;
}

function getSpawningBadgeClass(likelihood: string): string {
  const lower = likelihood.toLowerCase();
  if (lower === "peak") {
    return "bg-primary text-on-primary border-primary";
  }
  if (lower === "high") {
    return "bg-danger text-on-danger border-danger";
  }
  if (lower === "moderate") {
    return "bg-warning text-on-warning border-warning";
  }
  return "bg-surface-container-low text-on-surface-variant border-outline-variant";
}

function getTrendMeta(trend: string | null | undefined): {
  readonly icon: "trend-rising" | "trend-falling" | "trend-steady";
  readonly label: string;
  readonly colorClass: string;
} {
  const normalized = trend?.trim().toLowerCase() ?? "";
  if (normalized === "rising") {
    return { icon: "trend-rising", label: "6h Rising", colorClass: "text-success" };
  }
  if (normalized === "falling") {
    return { icon: "trend-falling", label: "6h Falling", colorClass: "text-offline" };
  }
  return { icon: "trend-steady", label: "6h Steady", colorClass: "text-on-surface-variant" };
}

function pickDefaultLake(
  lakes: readonly ConditionsLakeOption[],
  activeLake: string | null | undefined,
  lastViewedLake: string | null,
): string {
  if (lakes.length === 0) {
    return "";
  }
  const candidates = [activeLake, lastViewedLake].filter(
    (v): v is string => Boolean(v && v.trim()),
  );
  for (const candidate of candidates) {
    const match = lakes.find(
      (item) => item.lake.trim().toLowerCase() === candidate.trim().toLowerCase(),
    );
    if (match) {
      return match.lake;
    }
  }
  return (lakes.find((item) => item.configured) ?? lakes[0])?.lake ?? "";
}

function safeReadLastLake(): string | null {
  try {
    return window.localStorage.getItem(LAST_LAKE_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function ConditionsTab() {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    rememberViewedLake,
    notifySessionChanged,
  } = useApp();

  const isOfflineMode = !isOnline || isColdOfflineBoot;
  const isDemoMode = Boolean(bootstrap?.is_demo_mode);

  const [lakes, setLakes] = useState<ConditionsLakeOption[]>([]);
  const [selectedLakeName, setSelectedLakeName] = useState<string>("");
  const [dayOffset, setDayOffset] = useState<number>(0);
  const [conditions, setConditions] = useState<ConditionsResponse | null>(null);
  const [isLoadingLakes, setIsLoadingLakes] = useState<boolean>(true);
  const [isLoadingConditions, setIsLoadingConditions] = useState<boolean>(false);
  const [fetchFailedOffline, setFetchFailedOffline] = useState<boolean>(false);
  const [coordsSheetOpen, setCoordsSheetOpen] = useState<boolean>(false);
  const [coordsSheetMode, setCoordsSheetMode] = useState<"edit" | "new">("edit");
  const [retryNonce, setRetryNonce] = useState<number>(0);

  const conditionsReqIdRef = useRef(0);
  const selectedLakeRef = useRef(selectedLakeName);
  selectedLakeRef.current = selectedLakeName;

  const fallbackLakesFromBootstrap = useCallback((): ConditionsLakeOption[] => {
    const names = bootstrap?.tackle.lakes ?? [];
    return names.map((name) => ({
      lake: name,
      configured: false,
      latitude: null,
      longitude: null,
    }));
  }, [bootstrap?.tackle.lakes]);

  const loadLakes = useCallback(
    async (preferredLakeOverride?: string) => {
      setIsLoadingLakes(true);
      const activeLake = bootstrap?.active_session?.lake_name ?? null;
      const lastLake = preferredLakeOverride ?? safeReadLastLake();

      if (isOfflineMode) {
        const cached = !isDemoMode ? loadCachedConditionsLakes() : null;
        const resolved = cached && cached.length > 0 ? cached : fallbackLakesFromBootstrap();
        setLakes(resolved);
        const keepCurrent = resolved.find(
          (l) => l.lake.toLowerCase() === selectedLakeRef.current.toLowerCase(),
        );
        const nextLake = keepCurrent
          ? keepCurrent.lake
          : pickDefaultLake(resolved, activeLake, lastLake);
        setSelectedLakeName(nextLake);
        setIsLoadingLakes(false);
        return;
      }

      try {
        const { data, error, response } = await apiClient.GET("/api/conditions/lakes");
        if (error || !data) {
          throw toApiError(response, error);
        }
        setLakes(data.lakes);
        if (!isDemoMode) {
          saveCachedConditionsLakes(data.lakes);
        }
        const preferred = preferredLakeOverride
          ? data.lakes.find((l) => l.lake.toLowerCase() === preferredLakeOverride.toLowerCase())
              ?.lake ?? preferredLakeOverride
          : null;
        const keepCurrent =
          !preferred &&
          data.lakes.find((l) => l.lake.toLowerCase() === selectedLakeRef.current.toLowerCase())
            ?.lake;
        const nextLake =
          preferred || keepCurrent || pickDefaultLake(data.lakes, activeLake, lastLake);
        setSelectedLakeName(nextLake);
      } catch {
        const cached = !isDemoMode ? loadCachedConditionsLakes() : null;
        const resolved = cached && cached.length > 0 ? cached : fallbackLakesFromBootstrap();
        setLakes(resolved);
        if (!selectedLakeRef.current && resolved.length > 0) {
          setSelectedLakeName(pickDefaultLake(resolved, activeLake, lastLake));
        }
      } finally {
        setIsLoadingLakes(false);
      }
    },
    [bootstrap?.active_session?.lake_name, fallbackLakesFromBootstrap, isDemoMode, isOfflineMode],
  );

  useEffect(() => {
    void loadLakes();
  }, [loadLakes, retryNonce]);

  const selectedLakeOption = useMemo(
    () =>
      lakes.find((item) => item.lake.toLowerCase() === selectedLakeName.toLowerCase()) ?? null,
    [lakes, selectedLakeName],
  );

  // Fetch conditions report when online and a lake is selected
  useEffect(() => {
    if (!selectedLakeName) {
      setConditions(null);
      setIsLoadingConditions(false);
      return;
    }

    if (isOfflineMode) {
      setConditions(null);
      setFetchFailedOffline(true);
      setIsLoadingConditions(false);
      return;
    }

    let cancelled = false;
    const reqId = ++conditionsReqIdRef.current;
    setIsLoadingConditions(true);
    setFetchFailedOffline(false);

    async function loadConditions() {
      try {
        const { data, error, response } = await apiClient.GET("/api/conditions", {
          params: {
            query: {
              lake: selectedLakeName,
              day_offset: dayOffset,
            },
          },
        });
        if (cancelled || reqId !== conditionsReqIdRef.current) {
          return;
        }
        if (error || !data) {
          throw toApiError(response, error);
        }
        setConditions(data);
        setFetchFailedOffline(false);
      } catch {
        if (cancelled || reqId !== conditionsReqIdRef.current) {
          return;
        }
        setConditions(null);
        setFetchFailedOffline(true);
      } finally {
        if (!cancelled && reqId === conditionsReqIdRef.current) {
          setIsLoadingConditions(false);
        }
      }
    }

    void loadConditions();
    return () => {
      cancelled = true;
    };
  }, [selectedLakeName, dayOffset, isOfflineMode, retryNonce]);

  // True local offline lunar astronomy (phase + illumination always; moonrise/moonset when coords cached)
  const localTargetDate = useMemo(
    () => new Date(Date.now() + dayOffset * 86_400_000),
    [dayOffset],
  );
  const localMoon = useMemo(() => calculateMoonDetails(localTargetDate), [localTargetDate]);
  const localRiseSet = useMemo(() => {
    if (
      selectedLakeOption?.configured &&
      selectedLakeOption.latitude != null &&
      selectedLakeOption.longitude != null
    ) {
      return calculateMoonriseMoonset(
        localTargetDate,
        selectedLakeOption.latitude,
        selectedLakeOption.longitude,
      );
    }
    return null;
  }, [localTargetDate, selectedLakeOption]);

  const dayLabel = conditions?.day_label ?? formatLocalDayLabel(dayOffset);
  const hasSavedCoords = Boolean(
    selectedLakeOption?.configured &&
      selectedLakeOption.latitude != null &&
      selectedLakeOption.longitude != null,
  );
  const weatherReport = conditions?.report ?? null;
  const isWeatherUnavailableOffline =
    isOfflineMode ||
    fetchFailedOffline ||
    Boolean(conditions?.configured && weatherReport && !weatherReport.weather_available);

  const handleSelectLake = (lakeName: string) => {
    setSelectedLakeName(lakeName);
    rememberViewedLake(lakeName);
  };

  const handleCoordsSaved = async (saved: LakeLocationDTO) => {
    rememberViewedLake(saved.lake);
    await loadLakes(saved.lake);
    setRetryNonce((n) => n + 1);
    notifySessionChanged();
  };

  const openEditCoords = () => {
    setCoordsSheetMode("edit");
    setCoordsSheetOpen(true);
  };

  const openNewCoords = () => {
    setCoordsSheetMode("new");
    setCoordsSheetOpen(true);
  };

  const stepOffset = (delta: number) => {
    setDayOffset((prev) => Math.max(MIN_OFFSET, Math.min(MAX_OFFSET, prev + delta)));
  };

  const offsetPillText =
    dayOffset === 0 ? "0d (Now)" : dayOffset > 0 ? `+${dayOffset}d` : `${dayOffset}d`;

  const lunarDisplayPhase =
    !isWeatherUnavailableOffline && weatherReport ? weatherReport.moon_phase : localMoon.phase_name;
  const lunarDisplayPct =
    !isWeatherUnavailableOffline && weatherReport
      ? weatherReport.moon_illumination_pct
      : localMoon.illumination_pct;
  const lunarDisplayRise =
    !isWeatherUnavailableOffline && weatherReport
      ? weatherReport.moonrise_label
      : localRiseSet
        ? localRiseSet.moonrise_at
          ? formatLunarTimeUtc(localRiseSet.moonrise_at)
          : "None today"
        : "Needs coords";
  const lunarDisplaySet =
    !isWeatherUnavailableOffline && weatherReport
      ? weatherReport.moonset_label
      : localRiseSet
        ? localRiseSet.moonset_at
          ? formatLunarTimeUtc(localRiseSet.moonset_at)
          : "None today"
        : "Needs coords";

  return (
    <div className="flex flex-col gap-gutter-md" data-testid="conditions-tab">
      {/* Lake Selector & -7..+7 Day Scrubber */}
      <section
        aria-label="Lake and time window controls"
        className="bg-surface-container-low border border-outline-variant rounded p-gutter-md flex flex-col gap-gutter-md"
      >
        <div className="flex flex-col gap-gutter-xs">
          <div className="flex items-center justify-between gap-gutter-sm flex-wrap">
            <label
              htmlFor="conditions-lake-select"
              className="font-label text-label-md text-on-surface-variant inline-flex items-center gap-gutter-xs"
            >
              <PixelIcon name="lake-pin" size={14} />
              <span>Select Lake</span>
            </label>

            {selectedLakeOption && (
              <button
                type="button"
                data-testid="conditions-coords-badge"
                onClick={openEditCoords}
                className={`min-h-[32px] px-gutter-sm rounded-sm border font-mono text-mono-md tabular-nums transition-transform duration-100 active:scale-[0.98] ${
                  hasSavedCoords
                    ? "bg-surface-container border-outline text-secondary"
                    : "bg-surface-container border-warning text-warning"
                }`}
              >
                {hasSavedCoords &&
                selectedLakeOption.latitude != null &&
                selectedLakeOption.longitude != null
                  ? formatCoordsBadge(
                      selectedLakeOption.latitude,
                      selectedLakeOption.longitude,
                    )
                  : "No Coords • Add"}
              </button>
            )}
          </div>

          <div className="relative">
            <select
              id="conditions-lake-select"
              value={selectedLakeName}
              disabled={lakes.length === 0 || isLoadingLakes}
              onChange={(e) => handleSelectLake(e.target.value)}
              className="w-full min-h-touch-min bg-surface-container border border-outline-variant rounded px-gutter-md pr-10 font-body text-body-md text-on-surface appearance-none focus:border-primary disabled:opacity-60"
            >
              {lakes.length === 0 ? (
                <option value="">No lakes configured yet</option>
              ) : (
                lakes.map((item) => (
                  <option key={item.lake} value={item.lake}>
                    {item.configured ? item.lake : `${item.lake} (No Coords)`}
                  </option>
                ))
              )}
            </select>
            <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center">
              <PixelIcon name="ui-chevron-down" size={16} />
            </span>
          </div>
        </div>

        {/* -7..+7 Day Time Scrubber */}
        <div className="flex flex-col gap-gutter-sm pt-gutter-xs border-t border-outline-variant">
          <div className="flex items-center justify-between gap-gutter-sm">
            <label
              htmlFor="conditions-day-scrubber"
              className="font-label text-label-md text-on-surface-variant"
            >
              Time Window
            </label>
            <span
              data-testid="conditions-day-label"
              className="font-mono text-mono-md text-secondary tabular-nums"
            >
              {dayLabel}
            </span>
          </div>

          <div className="flex flex-col gap-gutter-xs">
            <input
              id="conditions-day-scrubber"
              type="range"
              min={MIN_OFFSET}
              max={MAX_OFFSET}
              step={1}
              value={dayOffset}
              aria-label="Day offset from today, minus 7 to plus 7 days"
              aria-valuetext={dayLabel}
              onChange={(e) => setDayOffset(Number.parseInt(e.target.value, 10))}
              className="sonar-slider"
            />
            <div className="flex items-center justify-between font-mono text-mono-md text-on-surface-variant tabular-nums">
              <span>-7d</span>
              <span className="text-primary">{offsetPillText}</span>
              <span>+7d</span>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-gutter-sm" role="group" aria-label="Step day offset">
            <button
              type="button"
              disabled={dayOffset <= MIN_OFFSET}
              onClick={() => stepOffset(-1)}
              className="min-h-touch-min rounded-sm bg-surface-container border border-outline-variant text-on-surface font-label text-label-md flex items-center justify-center gap-gutter-xs active:scale-[0.98] disabled:opacity-40"
            >
              <PixelIcon name="ui-chevron-right" size={14} className="rotate-180" />
              <span>-1d</span>
            </button>
            <button
              type="button"
              onClick={() => setDayOffset(0)}
              className={`min-h-touch-min rounded-sm border font-label text-label-md flex items-center justify-center active:scale-[0.98] ${
                dayOffset === 0
                  ? "bg-primary text-on-primary border-primary"
                  : "bg-surface-container text-on-surface border-outline-variant"
              }`}
            >
              Today
            </button>
            <button
              type="button"
              disabled={dayOffset >= MAX_OFFSET}
              onClick={() => stepOffset(1)}
              className="min-h-touch-min rounded-sm bg-surface-container border border-outline-variant text-on-surface font-label text-label-md flex items-center justify-center gap-gutter-xs active:scale-[0.98] disabled:opacity-40"
            >
              <span>+1d</span>
              <PixelIcon name="ui-chevron-right" size={14} />
            </button>
          </div>
        </div>
      </section>

      {/* Zero Lakes Empty State */}
      {!isLoadingLakes && lakes.length === 0 ? (
        <section
          data-testid="conditions-no-lakes-card"
          className="bg-surface-container border border-warning rounded-lg p-gutter-lg flex flex-col gap-gutter-md"
        >
          <div className="flex items-center gap-gutter-sm">
            <PixelIcon name="lake-pin" size={24} />
            <div className="flex flex-col">
              <span className="font-label text-label-sm text-warning uppercase">
                No Lakes Saved
              </span>
              <h2 className="font-headline text-headline-md text-on-surface">
                Add Your First Lake
              </h2>
            </div>
          </div>
          <p className="font-body text-body-md text-on-surface-variant text-pretty">
            Add a UK postcode or approximate coordinates (~1.1 km) to unlock live weather, pressure
            trends, UTC moonrise/moonset, and UK carp spawning estimates.
          </p>
          <button
            type="button"
            onClick={openNewCoords}
            className="w-full min-h-touch-min rounded-lg bg-primary text-on-primary font-headline text-title-md uppercase flex items-center justify-center gap-gutter-sm active:scale-[0.98]"
          >
            <PixelIcon name="ui-plus" size={18} />
            <span>Add Lake Coordinates</span>
          </button>
        </section>
      ) : isLoadingConditions ? (
        <div
          className="flex flex-col gap-gutter-md"
          aria-busy="true"
          data-testid="conditions-loading-skeleton"
        >
          <div className="h-44 rounded-lg bg-surface-container-low border border-outline-variant animate-pulse" />
          <div className="grid grid-cols-2 gap-gutter-md">
            <div className="h-28 rounded bg-surface-container-low border border-outline-variant animate-pulse" />
            <div className="h-28 rounded bg-surface-container-low border border-outline-variant animate-pulse" />
          </div>
          <div className="h-28 rounded bg-surface-container-low border border-outline-variant animate-pulse" />
        </div>
      ) : !hasSavedCoords && !isWeatherUnavailableOffline ? (
        /* Unconfigured lake coordinates card */
        <section
          data-testid="conditions-missing-coords-card"
          className="bg-surface-container border border-warning rounded-lg p-gutter-lg flex flex-col gap-gutter-md"
        >
          <div className="flex items-center gap-gutter-sm">
            <div className="w-10 h-10 rounded-sm bg-surface-container-lowest border border-warning flex items-center justify-center shrink-0">
              <PixelIcon name="lake-pin" size={24} />
            </div>
            <div className="flex flex-col">
              <span className="font-label text-label-sm text-warning uppercase">
                Missing Coordinates
              </span>
              <h2 className="font-headline text-headline-md text-on-surface">
                Set Lake Area (~1 km)
              </h2>
            </div>
          </div>

          <p className="font-body text-body-md text-on-surface-variant text-pretty">
            No approximate coordinates saved for {selectedLakeName} yet. Add a UK postcode or
            lat/lon to unlock live weather, pressure trends, and spawning estimates.
          </p>

          <button
            type="button"
            onClick={openEditCoords}
            className="w-full min-h-touch-min rounded-lg bg-primary text-on-primary font-headline text-title-md uppercase flex items-center justify-center gap-gutter-sm active:scale-[0.98]"
          >
            <PixelIcon name="ui-plus" size={18} />
            <span>Add Lake Coordinates</span>
          </button>
        </section>
      ) : isWeatherUnavailableOffline ? (
        /* True Offline / Weather-Unavailable Lunar-Only Mode */
        <section
          role="alert"
          data-testid="conditions-offline-banner"
          className="bg-surface-container-low border border-offline rounded p-gutter-md flex items-start justify-between gap-gutter-md"
        >
          <div className="flex items-start gap-gutter-sm min-w-0">
            <div className="w-9 h-9 rounded-sm bg-surface-container-lowest border border-offline flex items-center justify-center shrink-0">
              <PixelIcon name="status-offline" size={20} />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <span className="font-title text-title-md text-offline">
                Offline — Lunar-Only Mode
              </span>
              <p className="font-body text-body-md text-on-surface-variant text-pretty">
                Weather telemetry is unavailable right now. Moon phase and rise/set times are
                calculated locally; live weather and spawning radar will sync when signal returns.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setRetryNonce((n) => n + 1)}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-offline text-offline font-label text-label-md shrink-0 active:scale-[0.98]"
          >
            Retry
          </button>
        </section>
      ) : weatherReport ? (
        /* Online Configured Weather & Spawning Radar */
        <>
          <section
            aria-label="Carp Spawning Likelihood"
            data-testid="spawning-hero-card"
            className="bg-surface-container border border-outline rounded-lg p-gutter-lg flex flex-col gap-gutter-md"
          >
            <div className="flex items-start justify-between gap-gutter-sm">
              <div className="flex items-center gap-gutter-sm min-w-0">
                <div className="w-10 h-10 rounded-sm bg-surface-container-lowest border border-outline-variant flex items-center justify-center shrink-0">
                  <PixelIcon name="spawning-radar" size={24} />
                </div>
                <div className="flex flex-col min-w-0">
                  <span className="font-label text-label-sm text-on-surface-variant uppercase">
                    Spawning Radar
                  </span>
                  <h2 className="font-headline text-headline-md text-on-surface">
                    Carp Spawning Likelihood
                  </h2>
                </div>
              </div>

              <span
                data-testid="spawning-badge"
                className={`inline-flex items-center px-gutter-md py-gutter-xs rounded-sm border font-label text-label-md uppercase shrink-0 ${getSpawningBadgeClass(weatherReport.spawning.likelihood)}`}
              >
                {weatherReport.spawning.likelihood}
              </span>
            </div>

            {weatherReport.spawning.factors.length > 0 && (
              <ul className="flex flex-col gap-gutter-xs font-body text-body-md text-on-surface">
                {weatherReport.spawning.factors.map((factor, idx) => (
                  <li key={idx} className="text-pretty">
                    • {factor}
                  </li>
                ))}
              </ul>
            )}

            {/* Honest Backend Telemetry Tiles: 5d Mean, Air Temp, Score/100 */}
            <div className="grid grid-cols-3 gap-gutter-sm pt-gutter-sm border-t border-outline-variant">
              <div className="bg-surface-container-low border border-outline-variant rounded-sm px-gutter-sm py-gutter-xs flex flex-col">
                <span className="font-label text-label-sm text-on-surface-variant">5d Mean</span>
                <span
                  data-testid="spawn-5d-mean"
                  className="font-mono text-mono-lg text-secondary tabular-nums"
                >
                  {weatherReport.spawning.rolling_5d_temp_c != null
                    ? `${weatherReport.spawning.rolling_5d_temp_c.toFixed(1)}°C`
                    : "—"}
                </span>
              </div>
              <div className="bg-surface-container-low border border-outline-variant rounded-sm px-gutter-sm py-gutter-xs flex flex-col">
                <span className="font-label text-label-sm text-on-surface-variant">Air Temp</span>
                <span
                  data-testid="spawn-air-temp"
                  className="font-mono text-mono-lg text-on-surface tabular-nums"
                >
                  {weatherReport.temperature_c != null
                    ? `${weatherReport.temperature_c.toFixed(1)}°C`
                    : "—"}
                </span>
              </div>
              <div className="bg-surface-container-low border border-outline-variant rounded-sm px-gutter-sm py-gutter-xs flex flex-col">
                <span className="font-label text-label-sm text-on-surface-variant">Score</span>
                <span
                  data-testid="spawn-score"
                  className="font-mono text-mono-lg text-primary tabular-nums"
                >
                  {weatherReport.spawning.score != null
                    ? `${weatherReport.spawning.score}/100`
                    : "—"}
                </span>
              </div>
            </div>

            {weatherReport.spawning.disclaimer && (
              <p className="font-body text-label-sm text-on-surface-variant text-pretty">
                {weatherReport.spawning.disclaimer}
              </p>
            )}
          </section>

          {/* 2-Column Weather & Pressure Grid */}
          <section
            aria-label="Weather and barometric pressure"
            className="grid grid-cols-2 gap-gutter-md items-stretch"
          >
            <article className="bg-surface-container-low border border-outline-variant rounded p-gutter-md flex flex-col justify-between gap-gutter-sm h-full">
              <div className="flex items-center justify-between gap-gutter-xs">
                <span className="font-label text-label-md text-on-surface-variant">
                  Temp &amp; Wind
                </span>
                <PixelIcon name="weather-wind" size={20} />
              </div>
              <div className="flex flex-col gap-gutter-xs">
                <span className="font-display text-display-lg text-on-surface tabular-nums">
                  {weatherReport.temperature_c != null
                    ? `${Math.round(weatherReport.temperature_c)}°C`
                    : "—"}
                </span>
                <span
                  data-testid="conditions-wind"
                  className="font-mono text-mono-md text-secondary tabular-nums"
                >
                  {weatherReport.wind_speed_mph != null
                    ? `${weatherReport.wind_direction ? `${weatherReport.wind_direction} ` : ""}${Math.round(weatherReport.wind_speed_mph)} mph`
                    : "— mph"}
                </span>
              </div>
            </article>

            <article className="bg-surface-container-low border border-outline-variant rounded p-gutter-md flex flex-col justify-between gap-gutter-sm h-full">
              <div className="flex items-center justify-between gap-gutter-xs">
                <span className="font-label text-label-md text-on-surface-variant">Pressure</span>
                <PixelIcon name="weather-pressure" size={20} />
              </div>
              <div className="flex flex-col gap-gutter-xs">
                <span className="font-display text-display-lg text-on-surface tabular-nums">
                  {weatherReport.air_pressure_hpa != null ? (
                    <>
                      {Math.round(weatherReport.air_pressure_hpa)}{" "}
                      <span className="text-mono-md text-on-surface-variant">hPa</span>
                    </>
                  ) : (
                    "— hPa"
                  )}
                </span>
                {(() => {
                  const trendMeta = getTrendMeta(weatherReport.pressure_trend);
                  return (
                    <span
                      className={`inline-flex items-center gap-gutter-xs font-mono text-mono-md tabular-nums ${trendMeta.colorClass}`}
                    >
                      <PixelIcon name={trendMeta.icon} size={16} />
                      <span>{trendMeta.label}</span>
                    </span>
                  );
                })()}
              </div>
            </article>
          </section>
        </>
      ) : null}

      {/* Lunar Telemetry Card (ALWAYS shown — Online or True Offline Local Calc) */}
      <article
        aria-label="Lunar telemetry"
        data-testid="lunar-telemetry-card"
        className="bg-surface-container border border-outline rounded-lg p-gutter-lg flex flex-col gap-gutter-md"
      >
        <div className="flex items-center justify-between gap-gutter-sm">
          <div className="flex items-center gap-gutter-sm min-w-0">
            <div className="w-10 h-10 rounded-sm bg-surface-container-lowest border border-outline-variant flex items-center justify-center shrink-0">
              <PixelIcon name={getMoonPhaseIconName(lunarDisplayPhase)} size={24} />
            </div>
            <div className="flex flex-col min-w-0">
              <div className="flex items-center gap-gutter-xs flex-wrap">
                <span className="font-label text-label-sm text-on-surface-variant uppercase">
                  Lunar Telemetry
                </span>
                {(isWeatherUnavailableOffline || !hasSavedCoords) && (
                  <span className="px-gutter-xs rounded-sm bg-surface-container-lowest text-primary border border-outline-variant font-label text-label-sm uppercase">
                    Local Calc
                  </span>
                )}
              </div>
              <span
                data-testid="conditions-moon-phase"
                className="font-headline text-headline-md text-on-surface truncate"
              >
                {lunarDisplayPhase}
              </span>
            </div>
          </div>

          <span
            data-testid="conditions-moon-illum"
            className="font-display text-display-lg text-tertiary tabular-nums shrink-0"
          >
            {lunarDisplayPct.toFixed(1)}%
          </span>
        </div>

        <div className="grid grid-cols-2 gap-gutter-sm pt-gutter-sm border-t border-outline-variant">
          <div className="flex items-center gap-gutter-sm bg-surface-container-low border border-outline-variant rounded-sm px-gutter-sm py-gutter-sm">
            <PixelIcon name="moon-rise" size={18} />
            <div className="flex flex-col min-w-0">
              <span className="font-label text-label-sm text-on-surface-variant">Moonrise</span>
              <span
                data-testid="conditions-moonrise"
                className="font-mono text-mono-md text-on-surface tabular-nums truncate"
              >
                {lunarDisplayRise}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-gutter-sm bg-surface-container-low border border-outline-variant rounded-sm px-gutter-sm py-gutter-sm">
            <PixelIcon name="moon-set" size={18} />
            <div className="flex flex-col min-w-0">
              <span className="font-label text-label-sm text-on-surface-variant">Moonset</span>
              <span
                data-testid="conditions-moonset"
                className="font-mono text-mono-md text-on-surface tabular-nums truncate"
              >
                {lunarDisplaySet}
              </span>
            </div>
          </div>
        </div>
      </article>

      <AddLakeCoordsSheet
        open={coordsSheetOpen}
        onClose={() => setCoordsSheetOpen(false)}
        initialLakeName={coordsSheetMode === "new" ? "" : selectedLakeName}
        initialLatitude={
          coordsSheetMode === "edit" ? (selectedLakeOption?.latitude ?? null) : null
        }
        initialLongitude={
          coordsSheetMode === "edit" ? (selectedLakeOption?.longitude ?? null) : null
        }
        onSaved={(saved) => void handleCoordsSaved(saved)}
      />
    </div>
  );
}
