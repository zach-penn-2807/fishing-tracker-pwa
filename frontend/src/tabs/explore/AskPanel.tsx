import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  apiClient,
  type CatchDTO,
  type NLQPresetDTO,
  type NLQResponseDTO,
} from "../../api/client";
import { catchToLightboxItem, type LightboxPhotoItem } from "../../components/PhotoLightbox";
import { ChartRenderer } from "../../components/charts/ChartRenderer";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { useApp } from "../../context/AppContext";
import { formatShortDateTime } from "../../utils/datetime";
import { formatWeight, type WeightUnit } from "../../utils/formatting";
import { SafeMarkdown } from "../../utils/safeMarkdown";

export const INITIAL_VISIBLE_CATCHES = 5;

export interface AskPanelProps {
  readonly allTimePbGrams: number | null;
  readonly onOpenPhoto: (items: LightboxPhotoItem[], initialIndex: number) => void;
  readonly onSwitchToStats: () => void;
  readonly onRefineInFilter: (pills: readonly string[]) => void;
}

type LastQueryRef =
  | { readonly source: "preset"; readonly presetId: string }
  | { readonly source: "ai"; readonly question: string }
  | null;

function asNlqResponse(payload: unknown): NLQResponseDTO | null {
  if (!payload || typeof payload !== "object") {
    return null;
  }
  const obj = payload as Record<string, unknown>;
  if (typeof obj.answer === "string" && typeof obj.source === "string") {
    return payload as NLQResponseDTO;
  }
  return null;
}

export function AskPanel({
  allTimePbGrams,
  onOpenPhoto,
  onSwitchToStats,
  onRefineInFilter,
}: AskPanelProps) {
  const { bootstrap, isOnline, isColdOfflineBoot, weightUnit } = useApp();
  const isOfflineMode = !isOnline || isColdOfflineBoot;
  const isDemoMode = Boolean(bootstrap?.is_demo_mode);

  const [presets, setPresets] = useState<NLQPresetDTO[]>([]);
  const [presetsError, setPresetsError] = useState<string | null>(null);
  const [demoRemaining, setDemoRemaining] = useState<number | null>(
    bootstrap?.demo_nlq_remaining ?? null,
  );
  const [demoMax, setDemoMax] = useState<number>(3);

  const [questionInput, setQuestionInput] = useState<string>("");
  const [activePresetId, setActivePresetId] = useState<string | null>(null);
  const [activeResult, setActiveResult] = useState<NLQResponseDTO | null>(null);
  const [isQuerying, setIsQuerying] = useState<boolean>(false);
  const [isRefreshingUnit, setIsRefreshingUnit] = useState<boolean>(false);
  const [showAllCatches, setShowAllCatches] = useState<boolean>(false);

  const reqIdRef = useRef(0);
  const lastQueryRef = useRef<LastQueryRef>(null);
  const lastResultUnitRef = useRef<WeightUnit>(weightUnit);

  // Hydrate 5 dynamic zero-quota presets + Demo quota from GET /api/nlq/presets
  useEffect(() => {
    if (!bootstrap || bootstrap.is_locked || isOfflineMode) {
      return;
    }
    let cancelled = false;

    async function loadPresets() {
      setPresetsError(null);
      try {
        const { data, error } = await apiClient.GET("/api/nlq/presets");
        if (cancelled) return;
        if (error || !data) {
          setPresetsError("Unable to load preset queries right now.");
          return;
        }
        setPresets(data.presets);
        setDemoMax(data.demo_nlq_max_questions);
        if (data.demo_nlq_remaining != null) {
          setDemoRemaining(data.demo_nlq_remaining);
        }
      } catch {
        if (!cancelled) {
          setPresetsError("Unable to load preset queries right now.");
        }
      }
    }

    void loadPresets();
    return () => {
      cancelled = true;
    };
  }, [bootstrap, isOfflineMode]);

  const executePreset = useCallback(
    async (
      presetId: string,
      unit: WeightUnit,
      options?: { readonly silentUnitRefresh?: boolean },
    ) => {
      const reqId = ++reqIdRef.current;
      const isSilent = Boolean(options?.silentUnitRefresh);
      if (isSilent) {
        setIsRefreshingUnit(true);
      } else {
        setIsQuerying(true);
        setActivePresetId(presetId);
        setShowAllCatches(false);
      }

      try {
        const { data, error } = await apiClient.POST("/api/nlq/presets/{preset_id}", {
          params: { path: { preset_id: presetId } },
          body: { primary_unit: unit, max_catches: 50 },
        });
        if (reqId !== reqIdRef.current) return;
        if (error || !data) {
          if (!isSilent) {
            setActiveResult({
              question: presetId,
              source: "preset",
              is_supported: false,
              answer: "Unable to run that preset right now. Please try again.",
              filter_pills: [],
              matched_catches: [],
              total_matched: 0,
              effort_safe: false,
              from_cache: false,
              error: "Unable to run preset.",
              error_code: "api_error",
            });
          }
          return;
        }
        setActiveResult(data);
        if (data.demo_remaining != null) {
          setDemoRemaining(data.demo_remaining);
        }
        lastQueryRef.current = { source: "preset", presetId };
        lastResultUnitRef.current = unit;
      } catch {
        if (!isSilent && reqId === reqIdRef.current) {
          setActiveResult({
            question: presetId,
            source: "preset",
            is_supported: false,
            answer: "Network error while running preset. Please try again.",
            filter_pills: [],
            matched_catches: [],
            total_matched: 0,
            effort_safe: false,
            from_cache: false,
            error: "Network error.",
            error_code: "api_error",
          });
        }
      } finally {
        if (reqId === reqIdRef.current) {
          setIsQuerying(false);
          setIsRefreshingUnit(false);
        }
      }
    },
    [],
  );

  const executeQuestion = useCallback(
    async (
      rawQuestion: string,
      unit: WeightUnit,
      options?: { readonly silentUnitRefresh?: boolean },
    ) => {
      const cleaned = rawQuestion.trim();
      if (!cleaned) return;

      const reqId = ++reqIdRef.current;
      const isSilent = Boolean(options?.silentUnitRefresh);
      if (isSilent) {
        setIsRefreshingUnit(true);
      } else {
        setIsQuerying(true);
        setActivePresetId(null);
        setShowAllCatches(false);
      }

      try {
        const { data, error, response } = await apiClient.POST("/api/nlq/ask", {
          body: { question: cleaned, primary_unit: unit, max_catches: 50 },
        });
        if (reqId !== reqIdRef.current) return;

        // openapi-fetch returns 429/503 JSON payloads inside `error`.
        const parsedPayload = data ?? asNlqResponse(error);
        if (parsedPayload) {
          setActiveResult(parsedPayload);
          if (parsedPayload.demo_remaining != null) {
            setDemoRemaining(parsedPayload.demo_remaining);
          }
          if (!parsedPayload.error && parsedPayload.is_supported) {
            lastQueryRef.current = { source: "ai", question: cleaned };
            lastResultUnitRef.current = unit;
          }
          return;
        }

        if (!isSilent) {
          const fallbackMsg =
            response.status === 429
              ? "Query limit reached. All 5 instant preset buttons remain unlimited!"
              : "AI search is temporarily unavailable. All 5 instant preset buttons remain ready!";
          setActiveResult({
            question: cleaned,
            source: "ai",
            is_supported: false,
            answer: fallbackMsg,
            filter_pills: [],
            matched_catches: [],
            total_matched: 0,
            effort_safe: false,
            from_cache: false,
            error: fallbackMsg,
            error_code: response.status === 429 ? "rate_limited" : "api_error",
          });
        }
      } catch {
        if (!isSilent && reqId === reqIdRef.current) {
          setActiveResult({
            question: cleaned,
            source: "ai",
            is_supported: false,
            answer: "Network error while asking your logbook. Try again when online.",
            filter_pills: [],
            matched_catches: [],
            total_matched: 0,
            effort_safe: false,
            from_cache: false,
            error: "Network error.",
            error_code: "api_error",
          });
        }
      } finally {
        if (reqId === reqIdRef.current) {
          setIsQuerying(false);
          setIsRefreshingUnit(false);
        }
      }
    },
    [],
  );

  // Auto-refresh active preset or cached AI answer text when lb/oz <-> kg flips online (0 AI quota).
  useEffect(() => {
    if (isOfflineMode || !activeResult || !activeResult.is_supported || activeResult.error) {
      return;
    }
    if (lastResultUnitRef.current === weightUnit) {
      return;
    }
    const last = lastQueryRef.current;
    if (!last) {
      return;
    }
    if (last.source === "preset") {
      void executePreset(last.presetId, weightUnit, { silentUnitRefresh: true });
    } else {
      void executeQuestion(last.question, weightUnit, { silentUnitRefresh: true });
    }
  }, [activeResult, executePreset, executeQuestion, isOfflineMode, weightUnit]);

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (isOfflineMode || isQuerying || (isDemoMode && demoRemaining === 0)) {
      return;
    }
    const cleaned = questionInput.trim();
    if (!cleaned) return;
    void executeQuestion(cleaned, weightUnit);
  };

  const handleClear = () => {
    reqIdRef.current += 1;
    lastQueryRef.current = null;
    setActiveResult(null);
    setActivePresetId(null);
    setShowAllCatches(false);
    setIsQuerying(false);
  };

  const isDemoLimitReached = isDemoMode && demoRemaining === 0;
  const isRateLimitedError =
    activeResult?.error_code === "demo_limit_reached" ||
    activeResult?.error_code === "rate_limited";

  const matchedCatches: readonly CatchDTO[] = activeResult?.matched_catches ?? [];
  const visibleCatches = showAllCatches
    ? matchedCatches
    : matchedCatches.slice(0, INITIAL_VISIBLE_CATCHES);

  const lightboxItems = useMemo(() => {
    const items: LightboxPhotoItem[] = [];
    for (const c of matchedCatches) {
      const mapped = catchToLightboxItem(c);
      if (mapped) items.push(mapped);
    }
    return items;
  }, [matchedCatches]);

  const openPhotoForCatch = (catchId: number) => {
    const idx = lightboxItems.findIndex((item) => item.id === catchId);
    if (idx >= 0) {
      onOpenPhoto(lightboxItems, idx);
    }
  };

  // Offline Fallback State
  if (isOfflineMode) {
    return (
      <section
        data-testid="ask-offline-state"
        aria-label="Offline NLQ fallback"
        className="rounded-lg bg-surface-container border border-offline p-gutter-lg flex flex-col gap-gutter-md"
      >
        <div className="flex items-center gap-gutter-sm">
          <PixelIcon name="status-offline" size={20} />
          <h2 className="font-headline text-title-md text-offline">
            Offline — AI Queries Paused
          </h2>
        </div>
        <p className="font-body text-body-md text-on-surface-variant">
          Ask Your Logbook needs a mobile signal to run natural-language queries and presets.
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
    <div data-testid="ask-panel" className="flex flex-col gap-gutter-lg">
      {/* Search Bar & Dynamic Presets */}
      <section aria-labelledby="nlq-heading" className="flex flex-col gap-gutter-md">
        <div className="flex items-center justify-between gap-gutter-sm">
          <div className="flex items-center gap-gutter-sm">
            <PixelIcon name="ui-ai-sparkle" size={18} />
            <h2 id="nlq-heading" className="font-headline text-title-md text-on-surface">
              Ask Your Logbook
            </h2>
          </div>

          {isDemoMode && demoRemaining != null && (
            <span
              data-testid="demo-quota-badge"
              className={`font-headline text-label-sm px-gutter-sm py-gutter-xs rounded-sm border tabular-nums shrink-0 ${
                demoRemaining === 0
                  ? "text-danger bg-surface-container border-danger"
                  : "text-warning bg-surface-container-low border-outline-variant"
              }`}
            >
              {demoRemaining}/{demoMax} Demo queries left
            </span>
          )}
        </div>

        <form
          role="search"
          onSubmit={handleSubmit}
          className={`flex items-center gap-gutter-xs p-gutter-xs rounded bg-surface-container-low border transition-colors duration-100 ${
            isDemoLimitReached
              ? "border-outline-variant opacity-70"
              : "border-outline focus-within:border-primary"
          }`}
        >
          <input
            type="search"
            aria-label="Ask your logbook"
            value={questionInput}
            onChange={(e) => setQuestionInput(e.target.value)}
            disabled={isDemoLimitReached || isQuerying}
            placeholder={
              isDemoLimitReached
                ? "Demo AI limit reached — try presets below"
                : "e.g. Biggest mirrors on a Ronnie Rig?"
            }
            className="w-full min-h-touch-min bg-transparent border-0 px-gutter-md font-body text-body-md text-on-surface placeholder:text-on-surface-variant focus:outline-none disabled:cursor-not-allowed"
          />
          <button
            type="submit"
            aria-label="Run logbook query"
            disabled={isDemoLimitReached || isQuerying || !questionInput.trim()}
            className="inline-flex items-center justify-center shrink-0 min-w-touch-min min-h-touch-min rounded-sm bg-primary text-on-primary disabled:opacity-40 active:scale-[0.98] transition-transform duration-100"
          >
            <PixelIcon name="nav-explore" size={20} />
          </button>
        </form>

        {/* 5 Dynamic One-Tap Zero-Quota Preset Chips */}
        <div className="flex flex-col gap-gutter-xs">
          <span className="font-body text-label-sm text-on-surface-variant">
            Instant presets (zero AI quota used):
          </span>
          {presetsError ? (
            <p className="font-body text-label-sm text-offline">{presetsError}</p>
          ) : (
            <div
              role="region"
              aria-label="Preset logbook queries"
              className="flex items-center gap-gutter-sm overflow-x-auto pb-gutter-xs"
            >
              {presets.map((preset) => {
                const isSelected = activePresetId === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    aria-pressed={isSelected}
                    disabled={isQuerying}
                    onClick={() => {
                      setQuestionInput(preset.label);
                      void executePreset(preset.id, weightUnit);
                    }}
                    className={`shrink-0 min-h-touch-min px-gutter-md py-gutter-sm rounded-sm border font-headline text-label-md transition-colors duration-100 active:scale-[0.98] disabled:opacity-50 ${
                      isSelected
                        ? "bg-primary text-on-primary border-primary"
                        : "bg-surface-container text-on-surface border-outline-variant hover:border-primary"
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* Demo Limit Reached Card (Presets & Stats Remain Unlocked) */}
      {(isDemoLimitReached || isRateLimitedError) && !isQuerying && (
        <article
          data-testid="demo-limit-card"
          className="rounded-lg bg-surface-container border border-warning p-gutter-lg flex flex-col items-center text-center gap-gutter-md"
        >
          <div className="w-12 h-12 rounded bg-surface-container-low border border-warning flex items-center justify-center">
            <PixelIcon name="ui-lock" size={24} />
          </div>
          <div className="flex flex-col gap-gutter-xs">
            <h3 className="font-headline text-headline-md text-on-surface">
              {isDemoLimitReached ? "Demo Query Limit Reached" : "AI Query Rate Limited"}
            </h3>
            <p className="font-body text-body-md text-on-surface-variant">
              {isDemoLimitReached
                ? `You have used all ${demoMax} live Demo AI questions for this session. All 5 instant preset buttons and Stats remain unlocked!`
                : activeResult?.answer ??
                  "Please wait a moment before asking another free-text question. All 5 instant preset buttons remain unlocked!"}
            </p>
          </div>
          <button
            type="button"
            onClick={onSwitchToStats}
            className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-primary text-on-primary font-headline text-label-md uppercase active:scale-[0.98] transition-transform duration-100"
          >
            Open Stats
          </button>
        </article>
      )}

      {/* Loading Skeleton */}
      {isQuerying && (
        <article
          data-testid="nlq-loading-skeleton"
          aria-busy="true"
          className="rounded-lg bg-surface-container border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md animate-pulse"
        >
          <div className="flex items-center justify-between gap-gutter-sm">
            <div className="h-5 w-32 rounded-sm bg-surface-container-high" />
            <span className="font-headline text-label-sm text-secondary">Scanning logbook...</span>
          </div>
          <div className="flex flex-col gap-gutter-xs">
            <div className="h-4 w-full rounded-sm bg-surface-container-high" />
            <div className="h-4 w-4/5 rounded-sm bg-surface-container-high" />
          </div>
          <div className="h-28 w-full rounded-sm bg-surface-container-high" />
        </article>
      )}

      {/* Answer Card */}
      {!isQuerying && activeResult && !isRateLimitedError && (
        <article
          data-testid="nlq-answer-card"
          className="rounded-lg bg-surface-container border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md"
        >
          <header className="flex items-start justify-between gap-gutter-sm">
            <div className="flex flex-col gap-gutter-xs min-w-0">
              <div className="flex items-center gap-gutter-xs flex-wrap">
                <span className="px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-secondary">
                  {activeResult.source === "preset" ? "Instant Preset" : "AI Query"}
                </span>
                {activeResult.from_cache && (
                  <span className="px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-success">
                    Cached
                  </span>
                )}
                {isRefreshingUnit && (
                  <span className="font-mono text-[14px] text-secondary">Updating units...</span>
                )}
              </div>
              <h3 className="font-headline text-title-md text-on-surface break-words">
                {activeResult.question}
              </h3>
            </div>
            <button
              type="button"
              onClick={handleClear}
              className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container-low border border-outline-variant text-on-surface-variant font-headline text-label-sm shrink-0 hover:text-on-surface"
            >
              Clear
            </button>
          </header>

          {activeResult.error ? (
            <div
              role="alert"
              className="rounded-sm bg-surface-container-low border border-warning px-gutter-md py-gutter-sm font-body text-body-md text-warning"
            >
              {activeResult.answer}
            </div>
          ) : !activeResult.is_supported ? (
            <div className="rounded-sm bg-surface-container-low border border-outline px-gutter-md py-gutter-sm">
              <SafeMarkdown
                text={activeResult.answer}
                className="font-body text-body-md text-on-surface-variant"
              />
            </div>
          ) : (
            <>
              <SafeMarkdown
                text={activeResult.answer}
                className="font-body text-body-md text-on-surface"
              />

              {/* Read-only parsed filter pills + quick Refine in Filter shortcut */}
              {activeResult.filter_pills && activeResult.filter_pills.length > 0 && (
                <div
                  data-testid="nlq-filter-pills"
                  aria-label="Active query filters"
                  className="flex flex-wrap items-center gap-gutter-xs"
                >
                  {activeResult.filter_pills.map((pill) => (
                    <span
                      key={pill}
                      className="inline-flex items-center px-gutter-sm py-gutter-xs rounded-sm bg-secondary-container text-on-secondary-container border border-outline font-headline text-label-sm"
                    >
                      {pill}
                    </span>
                  ))}
                  <button
                    type="button"
                    onClick={() => onRefineInFilter(activeResult.filter_pills ?? [])}
                    className="inline-flex items-center gap-gutter-xs min-h-touch-min px-gutter-md rounded-sm bg-surface-container-low border border-secondary text-secondary font-headline text-label-sm active:scale-[0.98] transition-transform duration-100"
                  >
                    <PixelIcon name="ui-filter" size={14} />
                    <span>Refine in Filter</span>
                  </button>
                </div>
              )}

              {/* Zero Matches State */}
              {activeResult.total_matched === 0 ? (
                <div
                  data-testid="nlq-no-matches"
                  className="rounded bg-surface-container-low border border-outline-variant p-gutter-lg flex flex-col items-center text-center gap-gutter-sm"
                >
                  <PixelIcon name="badge-blank" size={28} />
                  <h4 className="font-headline text-headline-md text-on-surface">
                    No catches match
                  </h4>
                  <p className="font-body text-label-sm text-on-surface-variant">
                    Try broadening your question or running one of the 5 instant presets.
                  </p>
                  <button
                    type="button"
                    onClick={handleClear}
                    className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-surface-container text-secondary border border-outline font-headline text-label-md"
                  >
                    Clear Query
                  </button>
                </div>
              ) : (
                <>
                  {/* Embedded Emerald Sonar Chart */}
                  {activeResult.chart_kind && activeResult.chart_data && (
                    <ChartRenderer
                      chartKind={activeResult.chart_kind}
                      chartData={activeResult.chart_data as Record<string, unknown>}
                      weightUnit={weightUnit}
                    />
                  )}

                  {/* Matched Catches (Capped at 5 Initially with Expand Toggle) */}
                  {matchedCatches.length > 0 && (
                    <div
                      data-testid="nlq-matched-catches"
                      className="rounded bg-surface-container-low border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm"
                    >
                      <div className="flex items-center justify-between gap-gutter-sm">
                        <span className="font-headline text-label-md text-on-surface-variant">
                          Matched Catches
                        </span>
                        <span className="font-mono text-mono-md text-secondary tabular-nums">
                          {activeResult.total_matched}{" "}
                          {activeResult.total_matched === 1 ? "result" : "results"}
                        </span>
                      </div>

                      <div className="flex flex-col gap-gutter-sm">
                        {visibleCatches.map((c) => {
                          const isAllTimePb =
                            allTimePbGrams != null &&
                            allTimePbGrams > 0 &&
                            c.weight_grams === allTimePbGrams;
                          return (
                            <div
                              key={c.id}
                              data-testid="nlq-catch-row"
                              className={`rounded-sm bg-surface-container p-gutter-sm border flex items-center justify-between gap-gutter-sm ${
                                isAllTimePb ? "border-warning" : "border-outline-variant"
                              }`}
                            >
                              <div className="flex items-center gap-gutter-sm min-w-0">
                                {c.photo_key ? (
                                  <button
                                    type="button"
                                    aria-label={`View photo of ${c.carp_type} catch`}
                                    onClick={() => openPhotoForCatch(c.id)}
                                    className="w-12 h-12 rounded-sm overflow-hidden border border-outline shrink-0 bg-surface-container-lowest active:scale-[0.98]"
                                  >
                                    <img
                                      src={`/api/photos/${encodeURIComponent(c.photo_key)}`}
                                      alt={`${c.carp_type} from ${c.lake_name}`}
                                      className="w-full h-full object-cover"
                                    />
                                  </button>
                                ) : (
                                  <PixelIcon
                                    name={c.carp_type === "Mirror" ? "carp-mirror" : "carp-common"}
                                    size={20}
                                  />
                                )}
                                <div className="flex flex-col min-w-0">
                                  <div className="flex items-center gap-gutter-xs">
                                    <span className="font-headline text-label-md text-on-surface truncate">
                                      {c.carp_type} • {c.lake_name}
                                    </span>
                                    {isAllTimePb && <PixelIcon name="badge-pb" size={14} />}
                                  </div>
                                  <span className="font-body text-label-sm text-on-surface-variant truncate">
                                    {c.swim_name} • {c.rod}
                                    {c.bait ? ` • ${c.bait}` : ""}
                                  </span>
                                  <span className="font-mono text-[14px] text-secondary tabular-nums leading-tight">
                                    {formatShortDateTime(c.caught_at)}
                                  </span>
                                </div>
                              </div>

                              <span className="font-mono text-mono-md text-primary tabular-nums shrink-0">
                                {formatWeight(c.weight_grams, weightUnit, false)}
                              </span>
                            </div>
                          );
                        })}
                      </div>

                      {matchedCatches.length > INITIAL_VISIBLE_CATCHES && (
                        <button
                          type="button"
                          onClick={() => setShowAllCatches((prev) => !prev)}
                          className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-secondary font-headline text-label-sm hover:border-secondary"
                        >
                          {showAllCatches
                            ? "Show fewer catches"
                            : `Show all ${matchedCatches.length} catches`}
                        </button>
                      )}

                      {activeResult.total_matched > matchedCatches.length && (
                        <p className="font-body text-label-sm text-on-surface-variant text-center">
                          Showing top {matchedCatches.length} of {activeResult.total_matched}{" "}
                          matching catches.
                        </p>
                      )}
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </article>
      )}
    </div>
  );
}
