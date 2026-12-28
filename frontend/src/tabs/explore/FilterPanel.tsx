import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiClient,
  toApiError,
  type CatchDTO,
  type CatchMutationResponse,
  type CatchSortBy,
  type SwimStintDTO,
} from "../../api/client";
import {
  catchToLightboxItem,
  type LightboxPhotoItem,
} from "../../components/PhotoLightbox";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { EditCatchSheet } from "../../components/sheets/EditCatchSheet";
import { StintMismatchSheet } from "../../components/sheets/StintMismatchSheet";
import { useApp } from "../../context/AppContext";
import { formatShortDateTime } from "../../utils/datetime";
import { formatWeight } from "../../utils/formatting";
import { CompoundFilterSheet } from "./CompoundFilterSheet";
import {
  buildActiveFilterBadges,
  buildCatchesQueryParams,
  countActiveFilters,
  createEmptyFilterState,
  parseAskFilterPills,
  type CompoundFilterState,
} from "./filterUtils";

export const FILTER_PAGE_SIZE = 20;

export interface FilterPanelProps {
  readonly allTimePbGrams: number | null;
  readonly carriedFilterPills: readonly string[];
  readonly onConsumeCarriedPills: () => void;
  readonly onOpenPhoto: (items: LightboxPhotoItem[], initialIndex: number) => void;
  readonly onSwitchToStats: () => void;
}

function formatCompactMoon(phase: string, pct: number): string {
  const lower = phase.toLowerCase();
  const short = lower.includes("full")
    ? "Full"
    : lower.includes("new")
      ? "New"
      : lower.includes("gibbous")
        ? "Gibbous"
        : lower.includes("quarter")
          ? "Quarter"
          : "Crescent";
  return `${short} ${pct.toFixed(0)}%`;
}

export function FilterPanel({
  allTimePbGrams,
  carriedFilterPills,
  onConsumeCarriedPills,
  onOpenPhoto,
  onSwitchToStats,
}: FilterPanelProps) {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    sessionDataVersion,
    notifySessionChanged,
  } = useApp();
  const isOfflineMode = !isOnline || isColdOfflineBoot;

  const [filters, setFilters] = useState<CompoundFilterState>(() =>
    createEmptyFilterState(),
  );
  const [sortBy, setSortBy] = useState<CatchSortBy>("caught_at_desc");
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [isSheetOpen, setIsSheetOpen] = useState<boolean>(false);

  const [items, setItems] = useState<CatchDTO[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Inline edit + lazy stint mismatch state
  const [editingCatch, setEditingCatch] = useState<CatchDTO | null>(null);
  const [editingStints, setEditingStints] = useState<SwimStintDTO[]>([]);
  const [mismatchState, setMismatchState] = useState<{
    readonly catchRecord: CatchDTO;
    readonly suggestedStint: SwimStintDTO;
    readonly stints: SwimStintDTO[];
  } | null>(null);
  const [feedback, setFeedback] = useState<{
    readonly tone: "success" | "warning";
    readonly text: string;
  } | null>(null);

  const reqIdRef = useRef(0);
  const onConsumeRef = useRef(onConsumeCarriedPills);
  onConsumeRef.current = onConsumeCarriedPills;

  // Auto-hydrate carried pills from Ask Your Logbook -> "Refine in Filter"
  useEffect(() => {
    if (carriedFilterPills.length === 0) {
      return;
    }
    const parsed = parseAskFilterPills(carriedFilterPills);
    setFilters(parsed);
    setCurrentPage(1);
    onConsumeRef.current();
  }, [carriedFilterPills]);

  const lakes = useMemo(
    () => bootstrap?.tackle.lakes ?? [],
    [bootstrap?.tackle.lakes],
  );
  const swimsByLake = useMemo(
    () => bootstrap?.tackle.swims_by_lake ?? {},
    [bootstrap?.tackle.swims_by_lake],
  );
  const baits = useMemo(
    () => bootstrap?.tackle.baits ?? [],
    [bootstrap?.tackle.baits],
  );
  const rigs = useMemo(
    () => bootstrap?.tackle.rigs ?? [],
    [bootstrap?.tackle.rigs],
  );

  const getSwimsForLake = useCallback(
    (lakeName: string): string[] => {
      const target = lakeName.trim().toLowerCase();
      for (const [k, list] of Object.entries(swimsByLake)) {
        if (k.trim().toLowerCase() === target) {
          return [...list];
        }
      }
      const all: string[] = [];
      for (const list of Object.values(swimsByLake)) {
        all.push(...list);
      }
      return all;
    },
    [swimsByLake],
  );

  const fetchCatches = useCallback(async () => {
    if (isOfflineMode) {
      setIsLoading(false);
      return;
    }
    const reqId = ++reqIdRef.current;
    setIsLoading(true);
    setErrorMsg(null);

    const offset = (currentPage - 1) * FILTER_PAGE_SIZE;
    const query = buildCatchesQueryParams(filters, {
      sortBy,
      limit: FILTER_PAGE_SIZE,
      offset,
    });

    try {
      const { data, error, response } = await apiClient.GET("/api/catches", {
        params: { query },
      });
      if (reqId !== reqIdRef.current) return;
      if (error || !data) {
        throw toApiError(response, error);
      }
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setErrorMsg(err instanceof Error ? err.message : "Unable to load filtered catches.");
    } finally {
      if (reqId === reqIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [currentPage, filters, isOfflineMode, sortBy]);

  useEffect(() => {
    void fetchCatches();
  }, [fetchCatches, sessionDataVersion]);

  const activeCount = countActiveFilters(filters);
  const activeBadges = useMemo(
    () => buildActiveFilterBadges(filters, weightUnit),
    [filters, weightUnit],
  );
  const totalPages = Math.max(1, Math.ceil(total / FILTER_PAGE_SIZE));

  const lightboxItems = useMemo(() => {
    const list: LightboxPhotoItem[] = [];
    for (const c of items) {
      const mapped = catchToLightboxItem(c);
      if (mapped) list.push(mapped);
    }
    return list;
  }, [items]);

  const handleOpenPhotoForCatch = (catchId: number) => {
    const idx = lightboxItems.findIndex((item) => item.id === catchId);
    if (idx >= 0) {
      onOpenPhoto(lightboxItems, idx);
    }
  };

  const handleResetAll = () => {
    setFilters(createEmptyFilterState());
    setCurrentPage(1);
    setFeedback(null);
  };

  const handleCatchSaved = useCallback(
    async (result: CatchMutationResponse) => {
      if (result.notices && result.notices.length > 0) {
        setFeedback({ tone: "warning", text: result.notices.join(" ") });
      } else {
        setFeedback({ tone: "success", text: "Catch updated." });
      }
      notifySessionChanged();
      void fetchCatches();

      if (result.stint_mismatch) {
        try {
          const { data, error } = await apiClient.GET("/api/sessions/{session_id}", {
            params: { path: { session_id: result.catch.session_id } },
          });
          if (!error && data) {
            setMismatchState({
              catchRecord: result.catch,
              suggestedStint: result.stint_mismatch,
              stints: data.stints ?? [],
            });
          }
        } catch {
          // Catch itself is already saved; mismatch dialog simply skipped if session fetch fails.
        }
      }
    },
    [fetchCatches, notifySessionChanged],
  );

  const handleCatchDeleted = useCallback(() => {
    setFeedback({ tone: "success", text: "Catch deleted." });
    setEditingCatch(null);
    setEditingStints([]);
    if (items.length <= 1 && currentPage > 1) {
      setCurrentPage((prev) => Math.max(1, prev - 1));
    } else {
      void fetchCatches();
    }
    notifySessionChanged();
  }, [currentPage, fetchCatches, items.length, notifySessionChanged]);

  if (isOfflineMode) {
    return (
      <section
        data-testid="filter-offline-state"
        aria-label="Offline Filter fallback"
        className="rounded-lg bg-surface-container border border-offline p-gutter-lg flex flex-col gap-gutter-md"
      >
        <div className="flex items-center gap-gutter-sm">
          <PixelIcon name="status-offline" size={20} />
          <h2 className="font-headline text-title-md text-offline">
            Offline — Compound Filter Paused
          </h2>
        </div>
        <p className="font-body text-body-md text-on-surface-variant">
          Compound filtering needs a mobile signal to query the full logbook.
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

  return (
    <div data-testid="filter-panel" className="flex flex-col gap-gutter-md">
      {/* Header Controls: Open Filters + Sort + Quick Reset */}
      <div className="flex items-center justify-between gap-gutter-sm flex-wrap">
        <div className="flex items-center gap-gutter-sm">
          <button
            type="button"
            onClick={() => setIsSheetOpen(true)}
            className="min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary border border-primary font-headline text-label-md inline-flex items-center gap-gutter-xs active:scale-[0.98]"
          >
            <PixelIcon name="ui-filter" size={16} />
            <span>Open Filters</span>
            {activeCount > 0 && (
              <span
                data-testid="filter-active-count"
                className="px-gutter-xs py-[1px] rounded-sm bg-surface-container-lowest text-primary font-mono text-[14px] tabular-nums"
              >
                {activeCount}
              </span>
            )}
          </button>

          {activeCount > 0 && (
            <button
              type="button"
              onClick={handleResetAll}
              className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-on-surface border border-outline-variant font-headline text-label-sm hover:border-outline active:scale-[0.98]"
            >
              Reset
            </button>
          )}
        </div>

        <select
          aria-label="Sort filtered catches"
          value={sortBy}
          onChange={(e) => {
            setSortBy(e.target.value as CatchSortBy);
            setCurrentPage(1);
          }}
          className="min-h-touch-min rounded-sm bg-surface-container border border-outline-variant px-gutter-sm font-body text-body-md text-on-surface focus:border-primary focus:outline-none"
        >
          <option value="caught_at_desc">Newest</option>
          <option value="caught_at_asc">Oldest</option>
          <option value="weight_desc">Heaviest</option>
        </select>
      </div>

      {/* Removable Active Filter Summary Chips */}
      {activeBadges.length > 0 && (
        <div
          data-testid="active-filter-chips"
          aria-label="Active compound filters"
          className="flex flex-wrap gap-gutter-xs"
        >
          {activeBadges.map((badge) => (
            <button
              key={badge.id}
              type="button"
              aria-label={`Remove filter ${badge.label}`}
              onClick={() => {
                setFilters((prev) => badge.remove(prev));
                setCurrentPage(1);
              }}
              className="min-h-[38px] px-gutter-sm py-gutter-xs rounded-sm bg-secondary-container text-on-secondary-container border border-outline font-headline text-label-sm inline-flex items-center gap-gutter-xs active:scale-[0.98]"
            >
              <span>{badge.label}</span>
              <PixelIcon name="ui-close" size={12} />
            </button>
          ))}
        </div>
      )}

      {/* Status Feedback Banner */}
      {feedback && (
        <div
          role="status"
          className={`rounded-sm border px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm ${
            feedback.tone === "warning"
              ? "bg-surface-container border-warning text-warning"
              : "bg-surface-container border-primary text-primary"
          }`}
        >
          <span className="font-body text-label-sm">{feedback.text}</span>
          <button
            type="button"
            aria-label="Dismiss notice"
            onClick={() => setFeedback(null)}
            className="min-w-[32px] min-h-[32px] flex items-center justify-center"
          >
            <PixelIcon name="ui-close" size={12} />
          </button>
        </div>
      )}

      {/* Count Heading */}
      <div className="flex items-center justify-between gap-gutter-sm">
        <h2 className="font-headline text-title-md text-on-surface">
          Matching Catches
        </h2>
        <span
          data-testid="filter-results-total"
          className="font-mono text-mono-md text-secondary tabular-nums"
        >
          {total} {total === 1 ? "catch" : "catches"}
        </span>
      </div>

      {/* Loading Skeleton */}
      {isLoading && (
        <div
          data-testid="filter-loading-skeleton"
          aria-busy="true"
          className="flex flex-col gap-gutter-sm animate-pulse"
        >
          {Array.from({ length: 4 }, (_, idx) => (
            <div
              key={idx}
              className="h-28 rounded bg-surface-container border border-outline-variant"
            />
          ))}
        </div>
      )}

      {/* Error Retry */}
      {!isLoading && errorMsg && (
        <section
          role="alert"
          className="rounded-lg bg-surface-container border border-danger p-gutter-lg flex flex-col items-center text-center gap-gutter-sm"
        >
          <p className="font-body text-body-md text-danger">{errorMsg}</p>
          <button
            type="button"
            onClick={() => void fetchCatches()}
            className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-surface-container-high border border-outline text-primary font-headline text-label-md"
          >
            Retry
          </button>
        </section>
      )}

      {/* Empty Matches */}
      {!isLoading && !errorMsg && items.length === 0 && (
        <section
          data-testid="filter-empty-state"
          className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-xl flex flex-col items-center text-center gap-gutter-md"
        >
          <PixelIcon name="badge-blank" size={28} />
          <div className="flex flex-col gap-gutter-xs">
            <h3 className="font-headline text-headline-md text-on-surface">
              No Catches Match
            </h3>
            <p className="font-body text-body-md text-on-surface-variant">
              {activeCount > 0
                ? "Try loosening or resetting your compound filters to see more catches."
                : "Log your first carp catch to search and filter here."}
            </p>
          </div>
          {activeCount > 0 && (
            <button
              type="button"
              onClick={handleResetAll}
              className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-primary text-on-primary font-headline text-label-md uppercase"
            >
              Reset Filters
            </button>
          )}
        </section>
      )}

      {/* Catch Results List */}
      {!isLoading && !errorMsg && items.length > 0 && (
        <div className="flex flex-col gap-gutter-sm">
          {items.map((c) => {
            const isAllTimePb =
              allTimePbGrams != null &&
              allTimePbGrams > 0 &&
              c.weight_grams === allTimePbGrams;

            return (
              <article
                key={c.id}
                data-testid="filter-catch-card"
                className={`rounded bg-surface-container p-gutter-md border flex flex-col gap-gutter-sm ${
                  isAllTimePb ? "border-warning" : "border-outline-variant"
                }`}
              >
                <div className="flex items-start justify-between gap-gutter-sm">
                  <div className="flex items-start gap-gutter-sm min-w-0">
                    {c.photo_key ? (
                      <button
                        type="button"
                        aria-label={`View photo of ${c.carp_type} catch`}
                        onClick={() => handleOpenPhotoForCatch(c.id)}
                        className="w-14 h-16 rounded-sm overflow-hidden border border-outline shrink-0 bg-surface-container-lowest active:scale-[0.98]"
                      >
                        <img
                          src={`/api/photos/${encodeURIComponent(c.photo_key)}`}
                          alt={`${c.carp_type} from ${c.lake_name}`}
                          loading="lazy"
                          decoding="async"
                          className="w-full h-full object-cover"
                        />
                      </button>
                    ) : (
                      <span className="w-10 h-10 rounded-sm bg-surface-container-lowest border border-outline-variant flex items-center justify-center shrink-0">
                        <PixelIcon
                          name={c.carp_type === "Mirror" ? "carp-mirror" : "carp-common"}
                          size={18}
                        />
                      </span>
                    )}

                    <div className="flex flex-col min-w-0 gap-[2px]">
                      <div className="flex items-center gap-gutter-xs flex-wrap">
                        <span className="font-mono text-mono-lg text-primary tabular-nums leading-none whitespace-nowrap">
                          {formatWeight(c.weight_grams, weightUnit, false)}
                        </span>
                        {isAllTimePb && (
                          <span className="inline-flex items-center gap-[2px] px-gutter-xs py-[2px] rounded-sm bg-warning text-on-warning font-label text-label-sm">
                            <PixelIcon name="badge-pb" size={12} />
                            <span>PB</span>
                          </span>
                        )}
                      </div>
                      <span className="font-headline text-label-md text-on-surface truncate">
                        {c.carp_type} • {c.rod} Rod
                      </span>
                      <span className="font-body text-label-sm text-on-surface-variant truncate">
                        {c.lake_name} • {c.swim_name}
                      </span>
                      <span className="font-mono text-[14px] text-secondary tabular-nums leading-tight">
                        {formatShortDateTime(c.caught_at)}
                      </span>
                    </div>
                  </div>

                  <button
                    type="button"
                    aria-label={`Edit ${c.carp_type} catch`}
                    onClick={() => {
                      setEditingStints([]);
                      setEditingCatch(c);
                    }}
                    className="min-w-touch-min min-h-touch-min px-gutter-sm rounded-sm bg-surface-container-low border border-outline-variant text-secondary font-headline text-label-sm inline-flex items-center justify-center gap-[4px] shrink-0 hover:border-secondary active:scale-[0.98]"
                  >
                    <PixelIcon name="ui-edit" size={14} />
                    <span>Edit</span>
                  </button>
                </div>

                {/* Telemetry & Tackle Pills */}
                <div className="flex flex-wrap gap-gutter-xs">
                  {c.bait?.trim() && (
                    <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-on-surface">
                      <PixelIcon name="tackle-bait" size={12} />
                      <span>{c.bait}</span>
                    </span>
                  )}
                  {c.rig?.trim() && (
                    <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-on-surface">
                      <PixelIcon name="tackle-rig" size={12} />
                      <span>{c.rig}</span>
                    </span>
                  )}
                  {c.air_pressure_hpa != null && (
                    <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-mono text-[14px] text-secondary tabular-nums">
                      {Math.round(c.air_pressure_hpa)} hPa
                      {c.pressure_trend ? ` ${c.pressure_trend}` : ""}
                    </span>
                  )}
                  {c.wind_speed_mph != null && (
                    <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-mono text-[14px] text-secondary tabular-nums">
                      {c.wind_direction ? `${c.wind_direction} ` : ""}
                      {Math.round(c.wind_speed_mph)} mph
                    </span>
                  )}
                  <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-tertiary">
                    <PixelIcon name="moon-gibbous" size={12} />
                    <span>{formatCompactMoon(c.moon_phase, c.moon_illumination_pct)}</span>
                  </span>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Hardware Pagination Bar */}
      {!isLoading && !errorMsg && total > FILTER_PAGE_SIZE && (
        <nav
          aria-label="Filtered catches pagination"
          className="grid grid-cols-[1fr_auto_1fr] items-center gap-gutter-sm pt-gutter-xs"
        >
          <button
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setCurrentPage((prev) => Math.max(1, prev - 1))}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface font-headline text-label-md disabled:opacity-40"
          >
            Prev
          </button>
          <span className="font-mono text-mono-md text-secondary tabular-nums px-gutter-sm">
            {currentPage} / {totalPages}
          </span>
          <button
            type="button"
            disabled={currentPage >= totalPages}
            onClick={() => setCurrentPage((prev) => Math.min(totalPages, prev + 1))}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface font-headline text-label-md disabled:opacity-40"
          >
            Next
          </button>
        </nav>
      )}

      {/* Compound Filter Bottom Sheet */}
      <CompoundFilterSheet
        open={isSheetOpen}
        onClose={() => setIsSheetOpen(false)}
        value={filters}
        onApply={(next) => {
          setFilters(next);
          setCurrentPage(1);
        }}
        lakes={lakes}
        swimsByLake={swimsByLake}
        baits={baits}
        rigs={rigs}
        weightUnit={weightUnit}
      />

      {/* Shared Edit Catch Sheet */}
      <EditCatchSheet
        open={editingCatch !== null}
        onClose={() => {
          setEditingCatch(null);
          setEditingStints([]);
        }}
        catchRecord={editingCatch}
        stints={editingStints}
        knownSwims={editingCatch ? getSwimsForLake(editingCatch.lake_name) : []}
        knownBaits={baits}
        knownRigs={rigs}
        onSaved={(result) => void handleCatchSaved(result)}
        onDeleted={handleCatchDeleted}
      />

      {/* On-Demand Retroactive Stint Mismatch Sheet */}
      <StintMismatchSheet
        open={mismatchState !== null}
        onClose={() => setMismatchState(null)}
        catchRecord={mismatchState?.catchRecord ?? null}
        suggestedStint={mismatchState?.suggestedStint ?? null}
        sessionStints={mismatchState?.stints ?? []}
        onReassigned={() => {
          setMismatchState(null);
          setFeedback({ tone: "success", text: "Catch reassigned to matching swim stint." });
          void fetchCatches();
          notifySessionChanged();
        }}
        onAdjustTime={(record) => {
          const stints = mismatchState?.stints ?? [];
          setMismatchState(null);
          setEditingStints(stints);
          setEditingCatch(record);
        }}
      />
    </div>
  );
}
