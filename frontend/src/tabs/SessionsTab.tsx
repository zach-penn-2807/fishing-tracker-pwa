import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiClient,
  toApiError,
  type CatchDTO,
  type CatchMutationResponse,
  type SessionDetailDTO,
  type SessionSummaryDTO,
  type SwimStintDTO,
} from "../api/client";
import {
  PhotoLightbox,
  catchToLightboxItem,
  type LightboxPhotoItem,
} from "../components/PhotoLightbox";
import { PixelIcon } from "../components/icons/PixelIcons";
import { EditCatchSheet } from "../components/sheets/EditCatchSheet";
import { EditSessionSheet } from "../components/sheets/EditSessionSheet";
import { EditStintSheet } from "../components/sheets/EditStintSheet";
import { StintMismatchSheet } from "../components/sheets/StintMismatchSheet";
import { useApp } from "../context/AppContext";
import { loadCachedSessions, saveCachedSessions } from "../offline/queueStore";
import {
  formatClockTime,
  formatShortDateTime,
  formatStintRange,
} from "../utils/datetime";
import { formatCarpRatio, formatDuration, formatWeight } from "../utils/formatting";

export const SESSIONS_PAGE_SIZE = 10;

function formatSessionDate(iso: string): string {
  const short = formatShortDateTime(iso, " • ").split(" • ")[0] ?? iso;
  const yearMatch = /^(\d{4})-/.exec(iso.trim());
  return yearMatch?.[1] ? `${short} ${yearMatch[1]}` : short;
}

function formatSessionDateRange(startIso: string, endIso: string | null | undefined): string {
  const startLabel = formatSessionDate(startIso);
  if (!endIso) {
    return `${startLabel} • Active`;
  }
  const endLabel = formatSessionDate(endIso);
  if (startLabel === endLabel) {
    return `${startLabel} • Closed`;
  }
  return `${startLabel} – ${endLabel} • Closed`;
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
  return `${short} ${pct.toFixed(1)}%`;
}

export function SessionsTab() {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    queuedCount,
    openQueueSheet,
    setActiveTab,
    refreshBootstrap,
    notifySessionChanged,
    sessionDataVersion,
  } = useApp();

  const isOfflineMode = !isOnline || isColdOfflineBoot;
  const isDemoMode = Boolean(bootstrap?.is_demo_mode);

  // List view state
  const [selectedLake, setSelectedLake] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [sessions, setSessions] = useState<SessionSummaryDTO[]>([]);
  const [totalSessions, setTotalSessions] = useState(0);
  const [isLoadingList, setIsLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [usingCachedList, setUsingCachedList] = useState(false);

  // True all-time PB (only lights up gold PB badge on an exact match)
  const [allTimePbGrams, setAllTimePbGrams] = useState<number | null>(null);
  const [pbRefreshNonce, setPbRefreshNonce] = useState(0);

  // Detail view state
  const [selectedSessionId, setSelectedSessionId] = useState<number | null>(null);
  const [sessionDetail, setSessionDetail] = useState<SessionDetailDTO | null>(null);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  // Inline edit sheets & feedback
  const [editingSessionOpen, setEditingSessionOpen] = useState(false);
  const [editingStint, setEditingStint] = useState<SwimStintDTO | null>(null);
  const [editingCatch, setEditingCatch] = useState<CatchDTO | null>(null);
  const [mismatchState, setMismatchState] = useState<{
    readonly catchRecord: CatchDTO;
    readonly suggestedStint: SwimStintDTO;
  } | null>(null);
  const [feedback, setFeedback] = useState<{
    readonly tone: "success" | "warning" | "danger";
    readonly text: string;
  } | null>(null);

  // Lightbox state
  const [lightboxState, setLightboxState] = useState<{
    readonly open: boolean;
    readonly initialIndex: number;
  }>({ open: false, initialIndex: 0 });

  const listReqIdRef = useRef(0);
  const detailReqIdRef = useRef(0);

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

  const allSwims = useMemo(() => {
    const map = bootstrap?.tackle.swims_by_lake ?? {};
    const combined: string[] = [];
    for (const list of Object.values(map)) {
      combined.push(...list);
    }
    return combined;
  }, [bootstrap?.tackle.swims_by_lake]);

  const getSwimsForLake = useCallback(
    (lakeName: string): string[] => {
      const map = bootstrap?.tackle.swims_by_lake ?? {};
      const clean = lakeName.trim().toLowerCase();
      if (clean) {
        for (const [k, swims] of Object.entries(map)) {
          if (k.trim().toLowerCase() === clean && swims.length > 0) {
            return swims;
          }
        }
      }
      return allSwims;
    },
    [allSwims, bootstrap?.tackle.swims_by_lake],
  );

  // Non-blocking fetch of overall all-time PB weight from /api/analytics/snapshot
  useEffect(() => {
    if (!bootstrap || bootstrap.is_locked || isOfflineMode) {
      return;
    }
    let cancelled = false;
    async function loadAllTimePb() {
      try {
        const { data, error } = await apiClient.GET("/api/analytics/snapshot");
        if (cancelled || error || !data) {
          return;
        }
        const pb = data.summary.personal_best_grams;
        setAllTimePbGrams(pb > 0 ? pb : null);
      } catch {
        // Non-blocking: PB badge simply remains hidden if snapshot fails.
      }
    }
    void loadAllTimePb();
    return () => {
      cancelled = true;
    };
  }, [bootstrap, isOfflineMode, pbRefreshNonce, sessionDataVersion]);

  const loadSessionsList = useCallback(async () => {
    const reqId = ++listReqIdRef.current;
    setIsLoadingList(true);
    setListError(null);

    if (isOfflineMode) {
      if (!isDemoMode) {
        const cached = loadCachedSessions();
        if (cached) {
          const filtered = selectedLake
            ? cached.items.filter(
                (item) => item.lake_name.trim().toLowerCase() === selectedLake.trim().toLowerCase(),
              )
            : cached.items;
          const totalPagesOffline = Math.max(1, Math.ceil(filtered.length / SESSIONS_PAGE_SIZE));
          const safePage = Math.min(currentPage, totalPagesOffline);
          const startIdx = (safePage - 1) * SESSIONS_PAGE_SIZE;
          setSessions(filtered.slice(startIdx, startIdx + SESSIONS_PAGE_SIZE));
          setTotalSessions(filtered.length);
          setUsingCachedList(true);
          setListError(null);
          setIsLoadingList(false);
          return;
        }
      }
      setSessions([]);
      setTotalSessions(0);
      setUsingCachedList(false);
      setListError("Offline — reconnect to browse session history.");
      setIsLoadingList(false);
      return;
    }

    try {
      const offset = (currentPage - 1) * SESSIONS_PAGE_SIZE;
      const { data, error, response } = await apiClient.GET("/api/sessions", {
        params: {
          query: {
            limit: SESSIONS_PAGE_SIZE,
            offset,
            ...(selectedLake ? { lake_name: selectedLake } : {}),
          },
        },
      });
      if (reqId !== listReqIdRef.current) {
        return;
      }
      if (error || !data) {
        throw toApiError(response, error);
      }

      setSessions(data.items);
      setTotalSessions(data.total);
      setUsingCachedList(false);

      // Cache latest unfiltered page 1 (or seed cache if none exists) in Live/Test mode.
      if (!isDemoMode && ((currentPage === 1 && !selectedLake) || !loadCachedSessions())) {
        saveCachedSessions({
          items: data.items,
          total: data.total,
          lakeFilter: selectedLake,
          savedAt: new Date().toISOString(),
        });
      }
    } catch (err) {
      if (reqId !== listReqIdRef.current) {
        return;
      }
      if (!isDemoMode) {
        const cached = loadCachedSessions();
        if (cached) {
          const filtered = selectedLake
            ? cached.items.filter(
                (item) => item.lake_name.trim().toLowerCase() === selectedLake.trim().toLowerCase(),
              )
            : cached.items;
          setSessions([...filtered]);
          setTotalSessions(filtered.length);
          setUsingCachedList(true);
          setListError(null);
          setIsLoadingList(false);
          return;
        }
      }
      setUsingCachedList(false);
      setListError(err instanceof Error ? err.message : "Failed to load sessions.");
    } finally {
      if (reqId === listReqIdRef.current) {
        setIsLoadingList(false);
      }
    }
  }, [currentPage, isDemoMode, isOfflineMode, selectedLake]);

  useEffect(() => {
    void loadSessionsList();
  }, [loadSessionsList, sessionDataVersion]);

  const loadSessionDetail = useCallback(
    async (sessionId: number) => {
      if (isOfflineMode) {
        setDetailError("Offline — reconnect to open full session details and edit records.");
        setIsLoadingDetail(false);
        return;
      }
      const reqId = ++detailReqIdRef.current;
      setIsLoadingDetail(true);
      setDetailError(null);
      try {
        const { data, error, response } = await apiClient.GET("/api/sessions/{session_id}", {
          params: { path: { session_id: sessionId } },
        });
        if (reqId !== detailReqIdRef.current) {
          return;
        }
        if (error || !data) {
          throw toApiError(response, error);
        }
        setSessionDetail(data);
      } catch (err) {
        if (reqId !== detailReqIdRef.current) {
          return;
        }
        setDetailError(err instanceof Error ? err.message : "Failed to load session detail.");
      } finally {
        if (reqId === detailReqIdRef.current) {
          setIsLoadingDetail(false);
        }
      }
    },
    [isOfflineMode],
  );

  const openSessionDetail = (sessionId: number) => {
    setSelectedSessionId(sessionId);
    setSessionDetail(null);
    setFeedback(null);
    setLightboxState({ open: false, initialIndex: 0 });
    void loadSessionDetail(sessionId);
  };

  const closeSessionDetail = () => {
    setSelectedSessionId(null);
    setSessionDetail(null);
    setDetailError(null);
    setFeedback(null);
    setLightboxState({ open: false, initialIndex: 0 });
  };

  // Build ordered photo list for the shared PhotoLightbox
  const sessionPhotos: LightboxPhotoItem[] = useMemo(() => {
    const items: LightboxPhotoItem[] = [];
    for (const c of sessionDetail?.catches ?? []) {
      const mapped = catchToLightboxItem(c);
      if (mapped) {
        items.push(mapped);
      }
    }
    return items;
  }, [sessionDetail]);

  const openPhotoForCatch = (catchId: number) => {
    const idx = sessionPhotos.findIndex((p) => p.id === catchId);
    if (idx >= 0) {
      setLightboxState({ open: true, initialIndex: idx });
    }
  };

  const handleSessionMutationSync = async (nextSessionId: number | null) => {
    setPbRefreshNonce((n) => n + 1);
    notifySessionChanged();
    await refreshBootstrap();
    await loadSessionsList();
    if (nextSessionId != null) {
      await loadSessionDetail(nextSessionId);
    }
  };

  const handleCatchMutationResult = async (result: CatchMutationResponse) => {
    if (result.notices && result.notices.length > 0) {
      setFeedback({ tone: "warning", text: result.notices.join(" ") });
    } else {
      setFeedback({
        tone: "success",
        text: `Updated ${formatWeight(result.catch.weight_grams, weightUnit, false)} ${result.catch.carp_type}.`,
      });
    }
    if (result.stint_mismatch) {
      setMismatchState({
        catchRecord: result.catch,
        suggestedStint: result.stint_mismatch,
      });
    }
    await handleSessionMutationSync(selectedSessionId);
  };

  // Group session catches under each swim stint + defensive Unassigned group
  const groupedTimeline = useMemo(() => {
    if (!sessionDetail) {
      return {
        stintGroups: [] as { stint: SwimStintDTO; catches: CatchDTO[] }[],
        unassigned: [] as CatchDTO[],
      };
    }
    const stintsList = sessionDetail.stints ?? [];
    const catchesList = sessionDetail.catches ?? [];
    const knownStintIds = new Set(stintsList.map((s) => s.id));
    const buckets = new Map<number, CatchDTO[]>();
    const unassigned: CatchDTO[] = [];

    for (const c of catchesList) {
      if (c.swim_stint_id != null && knownStintIds.has(c.swim_stint_id)) {
        const list = buckets.get(c.swim_stint_id) ?? [];
        list.push(c);
        buckets.set(c.swim_stint_id, list);
      } else {
        unassigned.push(c);
      }
    }

    const stintGroups = stintsList.map((stint) => ({
      stint,
      catches: buckets.get(stint.id) ?? [],
    }));
    return { stintGroups, unassigned };
  }, [sessionDetail]);

  // --- DETAIL VIEW ---
  if (selectedSessionId != null) {
    const detailStints = sessionDetail?.stints ?? [];
    const detailCatches = sessionDetail?.catches ?? [];
    const totalCarp = detailCatches.length;
    const mirrorCount = detailCatches.filter((c) => c.carp_type === "Mirror").length;
    const commonCount = detailCatches.filter((c) => c.carp_type === "Common").length;
    const sessionHasAllTimePb =
      allTimePbGrams != null && detailCatches.some((c) => c.weight_grams === allTimePbGrams);

    return (
      <div className="flex flex-col gap-gutter-md" data-testid="sessions-detail-view">
        {/* Contextual Detail Header */}
        <div className="flex items-center justify-between gap-gutter-sm">
          <div className="flex items-center gap-gutter-sm min-w-0">
            <button
              type="button"
              onClick={closeSessionDetail}
              aria-label="Back to Sessions list"
              className="min-w-touch-min min-h-touch-min rounded-sm bg-surface-container text-secondary border border-outline-variant flex items-center justify-center shrink-0 transition-transform duration-100 active:scale-[0.98]"
            >
              <PixelIcon name="ui-chevron-right" size={16} className="rotate-180" />
            </button>
            <div className="flex flex-col min-w-0">
              <h2 className="font-headline text-headline-lg text-on-surface leading-tight truncate">
                {sessionDetail?.lake_name ?? "Session"}
              </h2>
              {sessionDetail && (
                <span className="font-mono text-mono-md text-secondary tabular-nums truncate">
                  {formatSessionDateRange(sessionDetail.start_time, sessionDetail.end_time)}
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            disabled={!sessionDetail || isOfflineMode}
            onClick={() => setEditingSessionOpen(true)}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-secondary border border-outline font-label text-label-sm inline-flex items-center gap-gutter-xs shrink-0 transition-transform duration-100 active:scale-[0.98] disabled:opacity-50"
          >
            <PixelIcon name="ui-edit" size={14} />
            <span>Edit</span>
          </button>
        </div>

        {feedback && (
          <div
            role="status"
            className={`rounded px-gutter-md py-gutter-sm border flex items-center justify-between gap-gutter-sm ${
              feedback.tone === "success"
                ? "bg-surface-container border-success text-success"
                : feedback.tone === "warning"
                  ? "bg-surface-container border-offline text-offline"
                  : "bg-surface-container-lowest border-danger text-danger"
            }`}
          >
            <span className="font-body text-label-sm">{feedback.text}</span>
            <button
              type="button"
              aria-label="Dismiss notice"
              onClick={() => setFeedback(null)}
              className="min-w-[32px] min-h-[32px] flex items-center justify-center shrink-0"
            >
              <PixelIcon name="ui-close" size={12} />
            </button>
          </div>
        )}

        {isLoadingDetail ? (
          <div className="flex flex-col gap-gutter-md" aria-busy="true" data-testid="detail-skeleton">
            <div className="h-32 rounded bg-surface-container-low border border-outline-variant animate-pulse" />
            <div className="h-20 rounded bg-surface-container-low border border-outline-variant animate-pulse" />
            <div className="h-36 rounded bg-surface-container-low border border-outline-variant animate-pulse" />
          </div>
        ) : detailError || !sessionDetail ? (
          <section className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-lg flex flex-col items-center gap-gutter-md text-center">
            <PixelIcon name={isOfflineMode ? "status-offline" : "badge-blank"} size={28} />
            <p className="font-body text-body-md text-on-surface-variant">
              {detailError ?? "Session could not be loaded."}
            </p>
            <div className="flex items-center gap-gutter-sm w-full">
              <button
                type="button"
                onClick={closeSessionDetail}
                className="flex-1 min-h-touch-min rounded-sm bg-surface-container border border-outline-variant text-on-surface font-label text-label-md"
              >
                Back to List
              </button>
              <button
                type="button"
                onClick={() => void loadSessionDetail(selectedSessionId)}
                className="flex-1 min-h-touch-min rounded-sm bg-primary text-on-primary font-label text-label-md"
              >
                Retry
              </button>
            </div>
          </section>
        ) : (
          <>
            {/* Session Summary Card */}
            <section
              aria-label="Session summary"
              className={`rounded bg-surface-container-low border ${
                sessionHasAllTimePb ? "border-warning" : "border-outline-variant"
              } p-gutter-md flex flex-col gap-gutter-md`}
            >
              <div className="grid grid-cols-3 gap-gutter-sm">
                <div className="rounded-sm bg-surface-container border border-outline-variant p-gutter-sm flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-sm text-on-surface-variant">Length</span>
                  <span className="font-mono text-mono-lg text-secondary tabular-nums">
                    {formatDuration(sessionDetail.start_time, sessionDetail.end_time)}
                  </span>
                </div>
                <div className="rounded-sm bg-surface-container border border-outline-variant p-gutter-sm flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-sm text-on-surface-variant">
                    Total Carp
                  </span>
                  <span className="font-mono text-mono-lg text-primary tabular-nums">
                    {totalCarp}
                  </span>
                </div>
                <div className="rounded-sm bg-surface-container border border-outline-variant p-gutter-sm flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-sm text-on-surface-variant">Swims</span>
                  <span className="font-mono text-mono-lg text-on-surface tabular-nums">
                    {detailStints.length}
                  </span>
                </div>
              </div>

              <div className="flex flex-col gap-gutter-xs pt-gutter-sm border-t border-outline-variant">
                <div className="flex items-center justify-between gap-gutter-sm flex-wrap">
                  <span className="font-body text-body-md text-on-surface">
                    {totalCarp === 0
                      ? "BLANK — 0 carp landed"
                      : formatCarpRatio(mirrorCount, commonCount)}
                  </span>
                  {sessionHasAllTimePb ? (
                    <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-warning text-on-warning font-label text-label-sm">
                      <PixelIcon name="badge-pb" size={14} />
                      <span>PB Session</span>
                    </span>
                  ) : totalCarp === 0 ? (
                    <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container text-on-surface-variant border border-outline-variant font-label text-label-sm">
                      <PixelIcon name="badge-blank" size={14} />
                      <span>BLANK</span>
                    </span>
                  ) : null}
                </div>
                {sessionDetail.notes?.trim() && (
                  <p className="font-body text-body-md text-on-surface-variant text-pretty">
                    {sessionDetail.notes}
                  </p>
                )}
              </div>
            </section>

            {/* Swim Timeline Ledger */}
            <section aria-label="Swim timeline ledger" className="flex flex-col gap-gutter-md">
              <div className="flex items-center justify-between gap-gutter-sm">
                <h3 className="font-headline text-headline-md text-on-surface">Swim Timeline</h3>
                <span className="font-mono text-mono-md text-secondary tabular-nums">
                  {detailStints.length}{" "}
                  {detailStints.length === 1 ? "swim" : "swims"} • {totalCarp} carp
                </span>
              </div>

              <div className="flex flex-col gap-gutter-md">
                {groupedTimeline.stintGroups.map(({ stint, catches: stintCatches }, idx) => (
                  <div key={stint.id} className="flex flex-col gap-gutter-sm">
                    <div className="rounded bg-surface-container-low border border-outline px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm">
                      <div className="flex items-center gap-gutter-sm min-w-0">
                        <PixelIcon name="swim-peg" size={16} />
                        <div className="flex flex-col min-w-0">
                          <div className="flex items-center gap-gutter-sm flex-wrap">
                            <h4 className="font-title text-title-md text-on-surface truncate">
                              {idx + 1}. {stint.swim_name}
                            </h4>
                            <span
                              className={`px-gutter-sm py-[2px] rounded-sm font-label text-label-sm ${
                                stintCatches.length === 0
                                  ? "bg-surface-container text-on-surface-variant border border-outline-variant"
                                  : "bg-surface-container-high text-primary border border-outline"
                              }`}
                            >
                              {stintCatches.length} carp
                            </span>
                          </div>
                          <span className="font-mono text-mono-md text-secondary tabular-nums">
                            {formatStintRange(stint.started_at, stint.ended_at ?? null)} (
                            {formatDuration(stint.started_at, stint.ended_at ?? null)})
                          </span>
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={isOfflineMode}
                        aria-label={`Edit stint ${stint.swim_name}`}
                        onClick={() => setEditingStint(stint)}
                        className="min-w-touch-min min-h-touch-min rounded-sm bg-surface-container text-secondary border border-outline-variant flex items-center justify-center shrink-0 active:scale-[0.98] disabled:opacity-50"
                      >
                        <PixelIcon name="ui-edit" size={14} />
                      </button>
                    </div>

                    <div className="flex flex-col gap-gutter-sm pl-gutter-sm border-l-2 border-outline-variant">
                      {stintCatches.length === 0 ? (
                        <div className="rounded bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-md flex items-center gap-gutter-sm text-on-surface-variant">
                          <PixelIcon name="badge-blank" size={16} />
                          <span className="font-body text-body-md">
                            No fish landed in this swim
                          </span>
                        </div>
                      ) : (
                        stintCatches.map((c) => (
                          <SessionCatchCard
                            key={c.id}
                            catchRecord={c}
                            weightUnit={weightUnit}
                            isAllTimePb={
                              allTimePbGrams != null && c.weight_grams === allTimePbGrams
                            }
                            editDisabled={isOfflineMode}
                            onEdit={() => setEditingCatch(c)}
                            onOpenPhoto={() => openPhotoForCatch(c.id)}
                          />
                        ))
                      )}
                    </div>
                  </div>
                ))}

                {/* Defensive group for legacy catches lacking a matching swim_stint_id */}
                {groupedTimeline.unassigned.length > 0 && (
                  <div className="flex flex-col gap-gutter-sm">
                    <div className="rounded bg-surface-container-low border border-warning px-gutter-md py-gutter-sm flex items-center gap-gutter-sm">
                      <PixelIcon name="status-offline" size={16} />
                      <h4 className="font-title text-title-md text-warning">
                        Unassigned Swim ({groupedTimeline.unassigned.length})
                      </h4>
                    </div>
                    <div className="flex flex-col gap-gutter-sm pl-gutter-sm border-l-2 border-warning/60">
                      {groupedTimeline.unassigned.map((c) => (
                        <SessionCatchCard
                          key={c.id}
                          catchRecord={c}
                          weightUnit={weightUnit}
                          isAllTimePb={
                            allTimePbGrams != null && c.weight_grams === allTimePbGrams
                          }
                          editDisabled={isOfflineMode}
                          onEdit={() => setEditingCatch(c)}
                          onOpenPhoto={() => openPhotoForCatch(c.id)}
                        />
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </section>
          </>
        )}

        {/* Shared Phase 15 Edit Sheets & Phase 16 Lightbox */}
        <EditSessionSheet
          open={editingSessionOpen}
          onClose={() => setEditingSessionOpen(false)}
          session={sessionDetail}
          knownLakes={knownLakes}
          onSaved={(updated) => {
            setSessionDetail(updated);
            setFeedback({ tone: "success", text: "Session updated." });
            void handleSessionMutationSync(updated.id);
          }}
          onDeleted={() => {
            closeSessionDetail();
            setPbRefreshNonce((n) => n + 1);
            notifySessionChanged();
            void refreshBootstrap();
            void loadSessionsList();
          }}
        />

        <EditStintSheet
          open={editingStint != null}
          onClose={() => setEditingStint(null)}
          stint={editingStint}
          knownSwims={getSwimsForLake(sessionDetail?.lake_name ?? "")}
          onSaved={() => {
            setFeedback({ tone: "success", text: "Swim stint updated." });
            void handleSessionMutationSync(selectedSessionId);
          }}
          onDeleted={(res) => {
            const msg = res.reopened_previous_stint
              ? `Stint deleted — reopened ${res.reopened_previous_stint.swim_name}.`
              : "Swim stint deleted.";
            setFeedback({ tone: "warning", text: msg });
            void handleSessionMutationSync(selectedSessionId);
          }}
        />

        <EditCatchSheet
          open={editingCatch != null}
          onClose={() => setEditingCatch(null)}
          catchRecord={editingCatch}
          stints={sessionDetail?.stints ?? []}
          knownSwims={getSwimsForLake(sessionDetail?.lake_name ?? "")}
          knownBaits={bootstrap?.tackle.baits ?? []}
          knownRigs={bootstrap?.tackle.rigs ?? []}
          onSaved={(result) => void handleCatchMutationResult(result)}
          onDeleted={() => {
            setFeedback({ tone: "warning", text: "Catch deleted." });
            void handleSessionMutationSync(selectedSessionId);
          }}
        />

        <StintMismatchSheet
          open={mismatchState != null}
          onClose={() => setMismatchState(null)}
          catchRecord={mismatchState?.catchRecord ?? null}
          suggestedStint={mismatchState?.suggestedStint ?? null}
          sessionStints={sessionDetail?.stints ?? []}
          onReassigned={(result) => void handleCatchMutationResult(result)}
          onAdjustTime={(c) => setEditingCatch(c)}
        />

        <PhotoLightbox
          open={lightboxState.open}
          onClose={() => setLightboxState({ open: false, initialIndex: 0 })}
          photos={sessionPhotos}
          initialIndex={lightboxState.initialIndex}
          allTimePbGrams={allTimePbGrams}
        />
      </div>
    );
  }

  // --- LIST VIEW ---
  const totalPages = Math.max(1, Math.ceil(totalSessions / SESSIONS_PAGE_SIZE));
  const safePage = Math.min(currentPage, totalPages);
  const startNum = totalSessions === 0 ? 0 : (safePage - 1) * SESSIONS_PAGE_SIZE + 1;
  const endNum = (safePage - 1) * SESSIONS_PAGE_SIZE + sessions.length;

  return (
    <div className="flex flex-col gap-gutter-md" data-testid="sessions-list-view">
      {/* Queued Offline Shortcut Banner */}
      {queuedCount > 0 && (
        <button
          type="button"
          onClick={openQueueSheet}
          className="w-full min-h-touch-min rounded bg-surface-container-low border border-offline px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm text-left active:scale-[0.98]"
        >
          <span className="inline-flex items-center gap-gutter-sm font-body text-label-sm text-offline">
            <PixelIcon name="status-offline" size={16} />
            <span>
              {queuedCount} queued offline {queuedCount === 1 ? "entry" : "entries"} waiting to
              sync
            </span>
          </span>
          <span className="font-label text-label-sm text-offline uppercase shrink-0">View</span>
        </button>
      )}

      {/* Offline Cached Read-Only Notice */}
      {usingCachedList && (
        <div
          role="status"
          data-testid="sessions-offline-cache-banner"
          className="rounded bg-surface-container-low border border-offline px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm"
        >
          <span className="font-body text-label-sm text-offline">
            Offline — showing cached sessions (editing disabled until online).
          </span>
          <button
            type="button"
            onClick={() => void loadSessionsList()}
            className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container border border-offline text-offline font-label text-label-sm shrink-0"
          >
            Retry
          </button>
        </div>
      )}

      {/* Horizontal Lake Filter Chip Bar */}
      <section aria-label="Lake filter" className="flex flex-col gap-gutter-xs">
        <div
          role="tablist"
          aria-label="Filter sessions by lake"
          className="flex items-center gap-gutter-sm overflow-x-auto py-gutter-xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={selectedLake === null}
            onClick={() => {
              setSelectedLake(null);
              setCurrentPage(1);
            }}
            className={`min-h-touch-min px-gutter-md rounded-sm border font-label text-label-md whitespace-nowrap shrink-0 transition-colors duration-100 active:scale-[0.98] ${
              selectedLake === null
                ? "bg-primary text-on-primary border-primary"
                : "bg-surface-container text-on-surface border-outline-variant"
            }`}
          >
            All Lakes
          </button>

          {knownLakes.map((lake) => {
            const isSelected = selectedLake === lake;
            return (
              <button
                key={lake}
                type="button"
                role="tab"
                aria-selected={isSelected}
                onClick={() => {
                  setSelectedLake(lake);
                  setCurrentPage(1);
                }}
                className={`min-h-touch-min px-gutter-md rounded-sm border font-label text-label-md whitespace-nowrap shrink-0 transition-colors duration-100 active:scale-[0.98] ${
                  isSelected
                    ? "bg-primary text-on-primary border-primary"
                    : "bg-surface-container text-on-surface border-outline-variant"
                }`}
              >
                {lake}
              </button>
            );
          })}
        </div>

        <div className="flex items-center justify-between gap-gutter-sm">
          <span
            data-testid="sessions-results-summary"
            className="font-mono text-mono-md text-on-surface-variant tabular-nums"
          >
            Showing {startNum}–{endNum} of {totalSessions}{" "}
            {totalSessions === 1 ? "session" : "sessions"}
          </span>
          <span className="font-label text-label-sm text-secondary truncate">
            {selectedLake ?? "All Lakes"}
          </span>
        </div>
      </section>

      {/* Content Area */}
      {isLoadingList ? (
        <div
          className="flex flex-col gap-gutter-md"
          aria-busy="true"
          data-testid="sessions-loading-skeleton"
        >
          {[0, 1, 2].map((key) => (
            <div
              key={key}
              className="h-28 rounded bg-surface-container-low border border-outline-variant p-gutter-md flex flex-col justify-between animate-pulse"
            >
              <div className="flex justify-between">
                <div className="h-5 w-32 rounded-sm bg-surface-container" />
                <div className="h-5 w-20 rounded-sm bg-surface-container" />
              </div>
              <div className="h-4 w-48 rounded-sm bg-surface-container" />
            </div>
          ))}
        </div>
      ) : listError ? (
        <section className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-lg flex flex-col items-center gap-gutter-md text-center">
          <PixelIcon name={isOfflineMode ? "status-offline" : "badge-blank"} size={28} />
          <p role="alert" className="font-body text-body-md text-on-surface-variant">
            {listError}
          </p>
          <button
            type="button"
            onClick={() => void loadSessionsList()}
            className="w-full min-h-touch-min rounded-sm bg-primary text-on-primary font-label text-label-md"
          >
            Retry
          </button>
        </section>
      ) : sessions.length === 0 ? (
        <section
          data-testid="sessions-empty-state"
          className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-lg flex flex-col items-center gap-gutter-md text-center"
        >
          <PixelIcon name="nav-sessions" size={32} />
          <div className="flex flex-col gap-gutter-xs">
            <h2 className="font-headline text-headline-md text-on-surface">
              {selectedLake ? `No sessions at ${selectedLake}` : "No sessions logged yet"}
            </h2>
            <p className="font-body text-body-md text-on-surface-variant">
              {selectedLake
                ? "Try clearing the lake filter or log a new session on this water."
                : "Start your first bankside session in the Log tab to build your history."}
            </p>
          </div>
          {selectedLake ? (
            <button
              type="button"
              onClick={() => {
                setSelectedLake(null);
                setCurrentPage(1);
              }}
              className="w-full min-h-touch-min rounded-sm bg-surface-container border border-outline text-secondary font-label text-label-md"
            >
              Show All Lakes
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setActiveTab("log")}
              className="w-full min-h-touch-min rounded-sm bg-primary text-on-primary font-label text-label-md uppercase"
            >
              Go to Log
            </button>
          )}
        </section>
      ) : (
        <section aria-label="Logged sessions" className="flex flex-col gap-gutter-md">
          {sessions.map((s) => {
            const isBlank = s.total_catches === 0;
            const isAllTimePb =
              allTimePbGrams != null &&
              s.pb_weight_grams != null &&
              s.pb_weight_grams === allTimePbGrams;
            const isActive = s.end_time == null;
            const cardBorder = isAllTimePb
              ? "border-warning"
              : isBlank
                ? "border-outline-variant"
                : "border-outline";
            const cardBg = isBlank ? "bg-surface-container-low" : "bg-surface-container";
            const swimsLabel = s.swims_fished === 1 ? "1 swim" : `${s.swims_fished} swims`;
            const catchText =
              s.total_catches === 1 ? "1 Catch" : `${s.total_catches} Catches`;

            return (
              <button
                key={s.id}
                type="button"
                data-testid={`session-card-${s.id}`}
                onClick={() => openSessionDetail(s.id)}
                className={`w-full text-left rounded ${cardBg} border ${cardBorder} p-gutter-md flex flex-col gap-gutter-sm transition-transform duration-100 active:scale-[0.98]`}
              >
                <div className="flex items-start justify-between gap-gutter-sm">
                  <div className="flex flex-col gap-gutter-xs min-w-0">
                    <div className="flex items-center gap-gutter-sm flex-wrap">
                      <h2 className="font-headline text-headline-md text-on-surface truncate">
                        {s.lake_name}
                      </h2>
                      {isAllTimePb && (
                        <span
                          data-testid={`session-pb-${s.id}`}
                          className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-warning text-on-warning font-label text-label-sm"
                        >
                          <PixelIcon name="badge-pb" size={14} />
                          <span>PB</span>
                        </span>
                      )}
                      {isActive && (
                        <span className="px-gutter-sm py-[2px] rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm uppercase">
                          Active
                        </span>
                      )}
                    </div>
                    <span className="font-body text-body-md text-on-surface-variant">
                      {formatSessionDate(s.start_time)}
                    </span>
                  </div>

                  <div className="flex flex-col items-end gap-gutter-xs shrink-0">
                    {isBlank ? (
                      <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container text-on-surface-variant border border-outline-variant font-label text-label-sm">
                        <PixelIcon name="badge-blank" size={14} />
                        <span>BLANK</span>
                      </span>
                    ) : (
                      <span className="inline-flex items-center px-gutter-sm py-gutter-xs rounded-sm bg-primary text-on-primary font-label text-label-sm">
                        {catchText}
                      </span>
                    )}
                    <span className="inline-flex items-center gap-gutter-xs font-mono text-mono-lg text-secondary tabular-nums">
                      <PixelIcon name="ui-clock" size={14} />
                      <span>{formatDuration(s.start_time, s.end_time)}</span>
                    </span>
                  </div>
                </div>

                <div className="pt-gutter-sm border-t border-outline-variant flex items-center justify-between gap-gutter-sm">
                  <div className="flex items-center gap-gutter-md">
                    <span className="inline-flex items-center gap-gutter-xs text-on-surface-variant font-label text-label-sm">
                      <PixelIcon name="swim-peg" size={14} />
                      <span>{swimsLabel}</span>
                    </span>
                    {s.photo_count > 0 && (
                      <span className="inline-flex items-center gap-gutter-xs text-secondary font-label text-label-sm">
                        <PixelIcon name="media-camera" size={14} />
                        <span className="font-mono text-mono-md tabular-nums">
                          {s.photo_count}
                        </span>
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-gutter-xs">
                    {!isBlank && s.pb_weight_grams != null ? (
                      <span className="font-mono text-mono-md text-on-surface tabular-nums">
                        Best {formatWeight(s.pb_weight_grams, weightUnit, false)}
                      </span>
                    ) : (
                      <span className="font-body text-body-md text-on-surface-variant">
                        No fish landed
                      </span>
                    )}
                    <PixelIcon name="ui-chevron-right" size={16} />
                  </div>
                </div>
              </button>
            );
          })}
        </section>
      )}

      {/* Hardware Pagination Bar */}
      {totalSessions > 0 && (
        <nav
          aria-label="Sessions pagination"
          className="pt-gutter-xs grid grid-cols-3 items-center gap-gutter-sm"
        >
          <button
            type="button"
            disabled={safePage <= 1 || isLoadingList}
            onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-on-surface border border-outline-variant font-label text-label-md flex items-center justify-center gap-gutter-xs disabled:opacity-40 transition-transform duration-100 active:scale-[0.98]"
          >
            <PixelIcon name="ui-chevron-right" size={14} className="rotate-180" />
            <span>Prev</span>
          </button>

          <div className="min-h-touch-min rounded-sm bg-surface-container-low border border-outline-variant flex items-center justify-center">
            <span
              data-testid="sessions-page-indicator"
              className="font-mono text-mono-lg text-on-surface tabular-nums"
            >
              {safePage} / {totalPages}
            </span>
          </div>

          <button
            type="button"
            disabled={safePage >= totalPages || isLoadingList}
            onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-secondary border border-outline font-label text-label-md flex items-center justify-center gap-gutter-xs disabled:opacity-40 transition-transform duration-100 active:scale-[0.98]"
          >
            <span>Next</span>
            <PixelIcon name="ui-chevron-right" size={14} />
          </button>
        </nav>
      )}
    </div>
  );
}

interface SessionCatchCardProps {
  readonly catchRecord: CatchDTO;
  readonly weightUnit: "lb" | "kg";
  readonly isAllTimePb: boolean;
  readonly editDisabled: boolean;
  readonly onEdit: () => void;
  readonly onOpenPhoto: () => void;
}

function SessionCatchCard({
  catchRecord,
  weightUnit,
  isAllTimePb,
  editDisabled,
  onEdit,
  onOpenPhoto,
}: SessionCatchCardProps) {
  const weightText = formatWeight(catchRecord.weight_grams, weightUnit, false);

  const pressureParts: string[] = [];
  if (catchRecord.air_pressure_hpa != null && Number.isFinite(catchRecord.air_pressure_hpa)) {
    pressureParts.push(`${Math.round(catchRecord.air_pressure_hpa)} hPa`);
  }
  if (catchRecord.pressure_trend?.trim()) {
    pressureParts.push(catchRecord.pressure_trend.trim());
  }
  const pressureLabel = pressureParts.join(" ");

  const windTempParts: string[] = [];
  if (catchRecord.wind_speed_mph != null && Number.isFinite(catchRecord.wind_speed_mph)) {
    const dir = catchRecord.wind_direction?.trim() ? `${catchRecord.wind_direction.trim()} ` : "";
    windTempParts.push(`${dir}${Math.round(catchRecord.wind_speed_mph)} mph`);
  }
  if (catchRecord.temperature_c != null && Number.isFinite(catchRecord.temperature_c)) {
    windTempParts.push(`${Math.round(catchRecord.temperature_c)}°C`);
  }
  const windTempLabel = windTempParts.join(" • ");

  const noteLine = [catchRecord.description?.trim(), catchRecord.notes?.trim()]
    .filter(Boolean)
    .join(" — ");

  return (
    <article
      className={`rounded bg-surface-container border ${
        isAllTimePb ? "border-warning" : "border-outline-variant"
      } p-gutter-md flex flex-col gap-gutter-sm`}
    >
      <div className="flex items-center justify-between gap-gutter-sm">
        <div className="flex items-center gap-gutter-sm min-w-0">
          <span className="bg-surface-container-lowest rounded-sm px-gutter-xs py-gutter-xs border border-outline-variant shrink-0 flex items-center justify-center">
            <PixelIcon
              name={catchRecord.carp_type === "Mirror" ? "carp-mirror" : "carp-common"}
              size={18}
            />
          </span>
          <div className="flex flex-col min-w-0">
            <span className="font-display text-display-lg text-on-surface tabular-nums leading-none whitespace-nowrap">
              {weightText}
            </span>
            <div className="flex items-center gap-gutter-sm flex-wrap">
              <span className="font-body text-body-md text-on-surface-variant">
                {catchRecord.carp_type} • {catchRecord.rod} Rod •{" "}
                <span className="font-mono text-mono-md text-secondary tabular-nums">
                  {formatClockTime(catchRecord.caught_at)}
                </span>
              </span>
              {isAllTimePb && (
                <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-warning text-on-warning font-label text-label-sm">
                  <PixelIcon name="badge-pb" size={14} />
                  <span>PB</span>
                </span>
              )}
            </div>
          </div>
        </div>

        <button
          type="button"
          disabled={editDisabled}
          aria-label={`Edit catch ${weightText}`}
          onClick={onEdit}
          className="min-w-touch-min min-h-touch-min rounded-sm bg-surface-container-high text-secondary border border-outline-variant flex items-center justify-center shrink-0 active:scale-[0.98] disabled:opacity-50"
        >
          <PixelIcon name="ui-edit" size={14} />
        </button>
      </div>

      <div className="flex flex-wrap gap-gutter-xs">
        {catchRecord.bait?.trim() && (
          <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-on-surface">
            <PixelIcon name="tackle-bait" size={12} />
            <span>{catchRecord.bait}</span>
          </span>
        )}
        {catchRecord.rig?.trim() && (
          <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-on-surface">
            <PixelIcon name="tackle-rig" size={12} />
            <span>{catchRecord.rig}</span>
          </span>
        )}
        {pressureLabel && (
          <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-mono text-mono-md text-secondary tabular-nums">
            <PixelIcon name="weather-pressure" size={12} />
            <span>{pressureLabel}</span>
          </span>
        )}
        {windTempLabel && (
          <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-mono text-mono-md text-secondary tabular-nums">
            <PixelIcon name="weather-wind" size={12} />
            <span>{windTempLabel}</span>
          </span>
        )}
        <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-tertiary">
          <PixelIcon name="moon-gibbous" size={12} />
          <span>{formatCompactMoon(catchRecord.moon_phase, catchRecord.moon_illumination_pct)}</span>
        </span>
      </div>

      {noteLine && (
        <p className="font-body text-body-md text-on-surface-variant text-pretty">{noteLine}</p>
      )}

      {catchRecord.photo_key && (
        <button
          type="button"
          onClick={onOpenPhoto}
          aria-label={`Open full-screen photo for ${weightText} ${catchRecord.carp_type}`}
          className="mt-gutter-xs rounded-sm bg-surface-container-low border border-outline p-gutter-xs flex items-center gap-gutter-md text-left transition-transform duration-100 active:scale-[0.98]"
        >
          <img
            src={`/api/photos/${catchRecord.photo_key}`}
            alt={`${weightText} ${catchRecord.carp_type} catch photo`}
            className="w-20 h-14 object-cover rounded-sm shrink-0 bg-surface-container-lowest"
          />
          <div className="flex flex-col gap-gutter-xs">
            <span className="inline-flex items-center gap-gutter-xs font-label text-label-sm text-secondary">
              <PixelIcon name="media-camera" size={14} />
              <span>Catch Photo</span>
            </span>
            <span className="font-body text-body-md text-on-surface-variant">
              Tap to view full screen
            </span>
          </div>
        </button>
      )}
    </article>
  );
}
