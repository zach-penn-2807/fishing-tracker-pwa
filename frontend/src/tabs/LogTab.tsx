import { useCallback, useEffect, useMemo, useState, type ChangeEvent, type FormEvent } from "react";
import {
  apiClient,
  toApiError,
  uploadCatchPhotoFile,
  type CarpType,
  type CatchCreateRequest,
  type CatchDTO,
  type CatchMutationResponse,
  type RodPosition,
  type SessionDetailDTO,
  type SwimStintDTO,
} from "../api/client";
import { Combobox } from "../components/Combobox";
import { PixelIcon } from "../components/icons/PixelIcons";
import { EditCatchSheet } from "../components/sheets/EditCatchSheet";
import { EditSessionSheet } from "../components/sheets/EditSessionSheet";
import { MoveEndSessionSheet } from "../components/sheets/MoveEndSessionSheet";
import { StintMismatchSheet } from "../components/sheets/StintMismatchSheet";
import { WeightPad, getDefaultCatchWeightGrams } from "../components/WeightPad";
import { useApp } from "../context/AppContext";
import {
  createCatchEvent,
  createStartSessionEvent,
  deriveQueuedCatchesForActiveSession,
} from "../offline/queueStore";
import {
  combineDateAndTime,
  formatClockTime,
  splitIsoDateAndTime,
  toLocalIsoMinute,
} from "../utils/datetime";
import { formatDuration, formatWeight } from "../utils/formatting";

const ROD_OPTIONS: readonly {
  readonly value: RodPosition;
  readonly icon: "rod-left" | "rod-middle" | "rod-right";
}[] = [
  { value: "Left", icon: "rod-left" },
  { value: "Middle", icon: "rod-middle" },
  { value: "Right", icon: "rod-right" },
];

export interface LogTabProps {
  readonly externalActionTrigger?: number;
  readonly externalEditSessionTrigger?: number;
}

export function LogTab({
  externalActionTrigger = 0,
  externalEditSessionTrigger = 0,
}: LogTabProps) {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    offlineQueue,
    enqueueOfflineEvent,
    openQueueSheet,
    effectiveActiveSession,
    sessionDataVersion,
    refreshBootstrap,
    notifySessionChanged,
    rememberViewedLake,
  } = useApp();

  // Hydrated full active session detail (stints + catches) when online
  const [sessionDetail, setSessionDetail] = useState<SessionDetailDTO | null>(null);
  const [, setClockTick] = useState(0);

  // Idle Start Session form state
  const [startLake, setStartLake] = useState("");
  const [startSwim, setStartSwim] = useState("");
  const [startDate, setStartDate] = useState(() => splitIsoDateAndTime(toLocalIsoMinute())[0]);
  const [startTime, setStartTime] = useState(() => splitIsoDateAndTime(toLocalIsoMinute())[1]);
  const [startNotes, setStartNotes] = useState("");
  const [isStartingSession, setIsStartingSession] = useState(false);

  // Active Quick Catch form state
  const [carpType, setCarpType] = useState<CarpType>("Mirror");
  const [rod, setRod] = useState<RodPosition>("Middle");
  const [weightGrams, setWeightGrams] = useState<number>(() =>
    getDefaultCatchWeightGrams(weightUnit),
  );
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [customTimeEnabled, setCustomTimeEnabled] = useState(false);
  const [catchDate, setCatchDate] = useState(() => splitIsoDateAndTime(toLocalIsoMinute())[0]);
  const [catchTime, setCatchTime] = useState(() => splitIsoDateAndTime(toLocalIsoMinute())[1]);
  const [bait, setBait] = useState("");
  const [rig, setRig] = useState("");
  const [description, setDescription] = useState("");
  const [catchNotes, setCatchNotes] = useState("");
  const [selectedPhotoFile, setSelectedPhotoFile] = useState<File | null>(null);
  const [localPhotoPreview, setLocalPhotoPreview] = useState<string | null>(null);
  const [isLoggingCatch, setIsLoggingCatch] = useState(false);

  // Feedback & Sheet states
  const [feedback, setFeedback] = useState<{
    readonly tone: "success" | "warning" | "danger";
    readonly text: string;
  } | null>(null);
  const [moveEndSheetOpen, setMoveEndSheetOpen] = useState(false);
  const [moveEndInitialTab, setMoveEndInitialTab] = useState<"move" | "end">("move");
  const [editingCatch, setEditingCatch] = useState<CatchDTO | null>(null);
  const [editingSessionOpen, setEditingSessionOpen] = useState(false);
  const [mismatchState, setMismatchState] = useState<{
    readonly catchRecord: CatchDTO;
    readonly suggestedStint: SwimStintDTO;
  } | null>(null);

  const isOfflineMode = !isOnline || isColdOfflineBoot;
  const isDemoOfflineBlocked = isOfflineMode && Boolean(bootstrap?.is_demo_mode);

  // Periodic 60s tick so active session elapsed duration updates live
  useEffect(() => {
    if (!effectiveActiveSession) {
      return;
    }
    const id = window.setInterval(() => setClockTick((t) => t + 1), 60_000);
    return () => window.clearInterval(id);
  }, [effectiveActiveSession]);

  // Respond to external header triggers (Session Action / Edit Session)
  useEffect(() => {
    if (externalActionTrigger > 0 && effectiveActiveSession) {
      setMoveEndInitialTab("move");
      setMoveEndSheetOpen(true);
    }
  }, [externalActionTrigger, effectiveActiveSession]);

  useEffect(() => {
    if (externalEditSessionTrigger > 0 && sessionDetail && !isOfflineMode) {
      setEditingSessionOpen(true);
    }
  }, [externalEditSessionTrigger, sessionDetail, isOfflineMode]);

  // Manage object URL lifecycle for local catch photo preview
  useEffect(() => {
    if (!selectedPhotoFile) {
      setLocalPhotoPreview(null);
      return;
    }
    if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
      setLocalPhotoPreview(null);
      return;
    }
    const url = URL.createObjectURL(selectedPhotoFile);
    setLocalPhotoPreview(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [selectedPhotoFile]);

  // Hydrate full active session detail (stints & catches) when online
  const loadActiveSessionDetail = useCallback(async () => {
    if (!bootstrap || bootstrap.is_locked || isOfflineMode) {
      if (!effectiveActiveSession) {
        setSessionDetail(null);
      }
      return;
    }
    if (!bootstrap.active_session) {
      setSessionDetail(null);
      return;
    }
    try {
      const { data, error } = await apiClient.GET("/api/sessions/active");
      if (!error) {
        setSessionDetail(data ?? null);
      }
    } catch {
      // Keep last known detail if network drops mid-fetch.
    }
  }, [bootstrap, effectiveActiveSession, isOfflineMode]);

  useEffect(() => {
    void loadActiveSessionDetail();
  }, [loadActiveSessionDetail, sessionDataVersion]);

  // Build autocomplete suggestion lists from bootstrap tackle options
  const knownLakes = useMemo(() => bootstrap?.tackle.lakes ?? [], [bootstrap?.tackle.lakes]);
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

  const knownBaits = useMemo(() => bootstrap?.tackle.baits ?? [], [bootstrap?.tackle.baits]);
  const knownRigs = useMemo(() => bootstrap?.tackle.rigs ?? [], [bootstrap?.tackle.rigs]);

  // Queued offline catches for the current session
  const queuedSessionCatches = useMemo(
    () =>
      bootstrap?.is_demo_mode
        ? []
        : deriveQueuedCatchesForActiveSession(offlineQueue, effectiveActiveSession?.lake_name),
    [bootstrap?.is_demo_mode, effectiveActiveSession?.lake_name, offlineQueue],
  );

  const queuedBestGrams = useMemo(
    () =>
      queuedSessionCatches.reduce<number | null>(
        (best, c) => (best == null || c.weight_grams > best ? c.weight_grams : best),
        null,
      ),
    [queuedSessionCatches],
  );

  const syncedCatches = useMemo(() => {
    if (!sessionDetail?.catches) {
      return [];
    }
    return [...sessionDetail.catches].sort((a, b) => b.caught_at.localeCompare(a.caught_at));
  }, [sessionDetail?.catches]);

  const handlePhotoPick = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null;
    event.target.value = "";
    if (!file) {
      return;
    }
    setSelectedPhotoFile(file);
  };

  async function handleStartSession(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isStartingSession) {
      return;
    }
    const cleanLake = startLake.trim();
    const cleanSwim = startSwim.trim();
    if (!cleanLake) {
      setFeedback({ tone: "danger", text: "Enter or select a lake to start a session." });
      return;
    }
    if (!cleanSwim) {
      setFeedback({ tone: "danger", text: "Enter or select a starting swim." });
      return;
    }
    if (isDemoOfflineBlocked) {
      setFeedback({
        tone: "warning",
        text: "Offline bankside logging is available in Live/Test mode. Reconnect to use Demo mode.",
      });
      return;
    }

    const startIso = combineDateAndTime(startDate, startTime);
    setIsStartingSession(true);
    setFeedback(null);

    try {
      if (isOfflineMode) {
        enqueueOfflineEvent(
          createStartSessionEvent({
            lakeName: cleanLake,
            swimName: cleanSwim,
            startTime: startIso,
            notes: startNotes.trim(),
          }),
        );
        rememberViewedLake(cleanLake);
        setStartNotes("");
        setFeedback({
          tone: "warning",
          text: `Session at ${cleanLake} (${cleanSwim}) queued offline — syncs when signal returns.`,
        });
        return;
      }

      const { data, error, response } = await apiClient.POST("/api/sessions", {
        body: {
          lake_name: cleanLake,
          starting_swim: cleanSwim,
          start_time: startIso,
          notes: startNotes.trim(),
        },
      });
      if (error || !data) {
        throw toApiError(response, error);
      }

      setSessionDetail(data);
      rememberViewedLake(data.lake_name);
      setStartNotes("");
      await refreshBootstrap();
      notifySessionChanged();
      setFeedback({
        tone: "success",
        text: `Started session at ${data.lake_name} (${cleanSwim}).`,
      });
    } catch (err) {
      setFeedback({
        tone: "danger",
        text: err instanceof Error ? err.message : "Failed to start session.",
      });
    } finally {
      setIsStartingSession(false);
    }
  }

  async function handleLogCatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!effectiveActiveSession || isLoggingCatch) {
      return;
    }
    if (weightGrams <= 0) {
      setFeedback({ tone: "danger", text: "Weight must be greater than zero." });
      return;
    }
    if (isDemoOfflineBlocked) {
      setFeedback({
        tone: "warning",
        text: "Offline catch logging is available in Live/Test mode. Reconnect to continue in Demo mode.",
      });
      return;
    }

    const caughtIso = customTimeEnabled
      ? combineDateAndTime(catchDate, catchTime)
      : toLocalIsoMinute();
    const cleanBait = bait.trim() || null;
    const cleanRig = rig.trim() || null;
    const cleanDesc = description.trim();
    const cleanNotes = catchNotes.trim();
    const activeSwimName =
      effectiveActiveSession.swim_name || sessionDetail?.active_stint?.swim_name || "Unknown Swim";

    setIsLoggingCatch(true);
    setFeedback(null);

    try {
      // Offline queuing path (zero signal OR active session was itself created offline)
      if (isOfflineMode || effectiveActiveSession.session_id == null) {
        enqueueOfflineEvent(
          createCatchEvent({
            lakeName: effectiveActiveSession.lake_name,
            swimName: activeSwimName,
            carpType,
            rod,
            weightGrams,
            caughtAt: caughtIso,
            bait: cleanBait,
            rig: cleanRig,
            description: cleanDesc,
            notes: cleanNotes,
          }),
        );
        setDescription("");
        setCatchNotes("");
        setSelectedPhotoFile(null);
        setCustomTimeEnabled(false);
        setWeightGrams(getDefaultCatchWeightGrams(weightUnit));
        setFeedback({
          tone: "warning",
          text: `Queued ${formatWeight(weightGrams, weightUnit, false)} ${carpType} offline — syncs automatically on reconnect.`,
        });
        return;
      }

      // Deferred non-blocking photo upload on Save
      let uploadedPhotoKey: string | null = null;
      const notices: string[] = [];
      if (selectedPhotoFile) {
        try {
          const uploaded = await uploadCatchPhotoFile(selectedPhotoFile);
          uploadedPhotoKey = uploaded.photo_key;
        } catch (photoErr) {
          const reason =
            photoErr instanceof Error && photoErr.message
              ? photoErr.message
              : "Photo upload failed.";
          notices.push(`Catch saved without photo (${reason}) — attach it in Edit once online.`);
        }
      }

      const payload: CatchCreateRequest = {
        session_id: effectiveActiveSession.session_id,
        lake_name: effectiveActiveSession.lake_name,
        swim_name: activeSwimName,
        swim_stint_id: sessionDetail?.active_stint?.id ?? null,
        carp_type: carpType,
        rod,
        weight_grams: Math.trunc(weightGrams),
        caught_at: caughtIso,
        description: cleanDesc,
        notes: cleanNotes,
        bait: cleanBait,
        rig: cleanRig,
        photo_key: uploadedPhotoKey,
      };

      const { data, error, response } = await apiClient.POST("/api/catches", {
        body: payload,
      });
      if (error || !data) {
        throw toApiError(response, error);
      }

      // Reset quick-entry transient fields
      setDescription("");
      setCatchNotes("");
      setSelectedPhotoFile(null);
      setCustomTimeEnabled(false);
      const [nowDate, nowTime] = splitIsoDateAndTime(toLocalIsoMinute());
      setCatchDate(nowDate);
      setCatchTime(nowTime);
      setWeightGrams(getDefaultCatchWeightGrams(weightUnit));

      const allNotices = [...notices, ...(data.notices ?? [])];
      const baseSummary = `Logged ${formatWeight(data.catch.weight_grams, weightUnit, false)} ${data.catch.carp_type} (${data.catch.rod} rod).`;
      setFeedback({
        tone: allNotices.length > 0 ? "warning" : "success",
        text: allNotices.length > 0 ? `${baseSummary} ${allNotices.join(" ")}` : baseSummary,
      });

      await loadActiveSessionDetail();
      await refreshBootstrap();
      notifySessionChanged();

      if (data.stint_mismatch) {
        setMismatchState({
          catchRecord: data.catch,
          suggestedStint: data.stint_mismatch,
        });
      }
    } catch (err) {
      setFeedback({
        tone: "danger",
        text: err instanceof Error ? err.message : "Failed to log catch.",
      });
    } finally {
      setIsLoggingCatch(false);
    }
  }

  const handleCatchEdited = async (result: CatchMutationResponse) => {
    const baseMsg = `Updated ${formatWeight(result.catch.weight_grams, weightUnit, false)} ${result.catch.carp_type}.`;
    const notices = result.notices ?? [];
    setFeedback({
      tone: notices.length > 0 ? "warning" : "success",
      text: notices.length > 0 ? `${baseMsg} ${notices.join(" ")}` : baseMsg,
    });
    await loadActiveSessionDetail();
    await refreshBootstrap();
    notifySessionChanged();

    if (result.stint_mismatch) {
      setMismatchState({
        catchRecord: result.catch,
        suggestedStint: result.stint_mismatch,
      });
    }
  };

  const handleCatchDeleted = async () => {
    setFeedback({ tone: "success", text: "Catch permanently deleted." });
    await loadActiveSessionDetail();
    await refreshBootstrap();
    notifySessionChanged();
  };

  // --- IDLE STATE (No Active Session) ---
  if (!effectiveActiveSession) {
    return (
      <div className="flex flex-col gap-gutter-md" data-testid="log-idle-view">
        {feedback && (
          <div
            role={feedback.tone === "danger" ? "alert" : "status"}
            className={`rounded bg-surface-container-high border px-gutter-md py-gutter-sm font-body text-body-md ${
              feedback.tone === "danger"
                ? "border-danger text-danger"
                : feedback.tone === "warning"
                  ? "border-offline text-offline"
                  : "border-success text-success"
            }`}
          >
            {feedback.text}
          </div>
        )}

        <section className="w-full rounded-lg bg-surface-container-low border border-outline-variant p-gutter-lg flex flex-col gap-gutter-lg">
          <header className="flex items-center justify-between gap-gutter-sm">
            <div className="flex items-center gap-gutter-sm">
              <PixelIcon name="app-radar-emblem" size={24} />
              <h2 className="font-headline text-headline-md text-on-surface">Start Session</h2>
            </div>
            <span className="font-mono text-mono-md text-secondary tabular-nums">IDLE</span>
          </header>

          {isDemoOfflineBlocked && (
            <div
              role="status"
              className="rounded bg-surface-container border border-offline px-gutter-md py-gutter-sm font-body text-label-sm text-offline"
            >
              Offline bankside logging is available in Live/Test mode. Reconnect to continue in
              Demo mode.
            </div>
          )}

          <form onSubmit={handleStartSession} noValidate className="flex flex-col gap-gutter-md">
            <Combobox
              label="Lake"
              icon="lake-pin"
              name="lake_name"
              required
              value={startLake}
              onChange={(val) => {
                setStartLake(val);
                if (feedback?.tone === "danger") setFeedback(null);
              }}
              options={knownLakes}
              placeholder="Select or type lake name"
            />

            <Combobox
              label="Starting Swim"
              icon="swim-peg"
              name="starting_swim"
              required
              value={startSwim}
              onChange={(val) => {
                setStartSwim(val);
                if (feedback?.tone === "danger") setFeedback(null);
              }}
              options={getSwimsForLake(startLake)}
              placeholder="e.g. Point Swim, Motorway Swim"
            />

            {/* Start Date + 24h Time */}
            <div className="flex flex-col gap-gutter-xs">
              <div className="flex items-center justify-between">
                <span className="font-label text-label-md text-on-surface-variant inline-flex items-center gap-gutter-xs">
                  <PixelIcon name="ui-clock" size={14} />
                  <span>Start Time (24h)</span>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    const [d, t] = splitIsoDateAndTime(toLocalIsoMinute());
                    setStartDate(d);
                    setStartTime(t);
                  }}
                  className="min-h-[36px] px-gutter-sm rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm"
                >
                  Now
                </button>
              </div>
              <div className="grid grid-cols-2 gap-gutter-sm">
                <input
                  type="date"
                  aria-label="Session start date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
                />
                <input
                  type="time"
                  aria-label="Session start time"
                  value={startTime}
                  onChange={(e) => setStartTime(e.target.value)}
                  className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
                />
              </div>
            </div>

            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-on-surface-variant">
                Session Notes (optional)
              </span>
              <textarea
                rows={2}
                value={startNotes}
                onChange={(e) => setStartNotes(e.target.value)}
                placeholder="e.g. 48h weekend session, light SW breeze"
                className="w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md p-gutter-md border border-outline-variant"
              />
            </label>

            <button
              type="submit"
              disabled={isStartingSession || isDemoOfflineBlocked}
              className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary active:scale-[0.98] transition-transform duration-100 disabled:opacity-50"
            >
              {isStartingSession
                ? "Starting..."
                : isOfflineMode
                  ? "QUEUE START SESSION"
                  : "START SESSION"}
            </button>
          </form>
        </section>
      </div>
    );
  }

  // --- ACTIVE SESSION STATE (Lower-60% Wet-Thumb Catch Logger) ---
  const totalVisibleCatches = queuedSessionCatches.length + syncedCatches.length;

  return (
    <div className="flex flex-col gap-gutter-md" data-testid="log-active-view">
      {/* Compact Active Session Info Strip (tap-to-edit session + elapsed timer) */}
      <div className="rounded bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm">
        <button
          type="button"
          disabled={isOfflineMode || !sessionDetail}
          onClick={() => setEditingSessionOpen(true)}
          aria-label="Edit active session details"
          className="flex items-center gap-gutter-sm min-w-0 text-left disabled:opacity-80"
        >
          <PixelIcon name="swim-peg" size={18} />
          <div className="flex flex-col min-w-0">
            <span className="font-title text-title-md text-on-surface truncate">
              {effectiveActiveSession.lake_name} /{" "}
              {effectiveActiveSession.swim_name || "Active Swim"}
            </span>
            <span className="font-mono text-mono-md text-secondary tabular-nums">
              {formatDuration(effectiveActiveSession.start_time)}
              {effectiveActiveSession.is_offline_only ? " • Offline" : ""}
            </span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            setMoveEndInitialTab("move");
            setMoveEndSheetOpen(true);
          }}
          className="min-h-touch-min px-gutter-sm rounded-sm bg-surface-container text-secondary border border-outline font-label text-label-sm inline-flex items-center gap-gutter-xs shrink-0 active:scale-[0.98]"
        >
          <PixelIcon name="ui-move-swim" size={14} />
          <span className="whitespace-nowrap">Session Action</span>
        </button>
      </div>

      {feedback && (
        <div
          role={feedback.tone === "danger" ? "alert" : "status"}
          data-testid="log-feedback"
          className={`rounded bg-surface-container-high border px-gutter-md py-gutter-sm font-body text-body-md ${
            feedback.tone === "danger"
              ? "border-danger text-danger"
              : feedback.tone === "warning"
                ? "border-offline text-offline"
                : "border-success text-success"
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Lower-60% Wet-Thumb Quick Catch Form */}
      <form onSubmit={handleLogCatch} noValidate className="flex flex-col gap-gutter-md">
        {/* 60px Carp Type XL Pills */}
        <div className="grid grid-cols-2 gap-gutter-sm" role="group" aria-label="Carp type">
          {(["Mirror", "Common"] as const).map((species) => {
            const active = carpType === species;
            return (
              <button
                key={species}
                type="button"
                aria-pressed={active}
                onClick={() => setCarpType(species)}
                className={`min-h-[60px] px-gutter-md rounded-lg border flex items-center justify-center gap-gutter-sm transition-transform duration-100 active:scale-[0.98] ${
                  active
                    ? "bg-primary text-on-primary border-primary"
                    : "bg-surface-container text-on-surface border-outline-variant"
                }`}
              >
                <span className="bg-surface-container-lowest rounded-sm px-gutter-xs py-gutter-xs flex items-center justify-center border border-outline-variant">
                  <PixelIcon
                    name={species === "Mirror" ? "carp-mirror" : "carp-common"}
                    size={20}
                  />
                </span>
                <span className="font-title text-title-md">{species}</span>
              </button>
            );
          })}
        </div>

        {/* 56px Rod Selector */}
        <div className="grid grid-cols-3 gap-gutter-sm" role="group" aria-label="Rod">
          {ROD_OPTIONS.map((item) => {
            const active = rod === item.value;
            return (
              <button
                key={item.value}
                type="button"
                aria-pressed={active}
                onClick={() => setRod(item.value)}
                className={`min-h-[56px] rounded border font-title text-title-md flex items-center justify-center gap-gutter-xs transition-transform duration-100 active:scale-[0.98] ${
                  active
                    ? "bg-secondary-container text-secondary border-secondary"
                    : "bg-surface-container text-on-surface border-outline-variant"
                }`}
              >
                <PixelIcon name={item.icon} size={18} />
                <span>{item.value}</span>
              </button>
            );
          })}
        </div>

        {/* 40px VT323 Weight Pad */}
        <WeightPad
          valueGrams={weightGrams}
          onChangeGrams={setWeightGrams}
          unit={weightUnit}
          label="Weight"
        />

        {/* Progressive-Disclosure Details & Auto-Fields Drawer */}
        <section className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-md flex flex-col gap-gutter-md">
          <button
            type="button"
            aria-expanded={detailsOpen}
            aria-controls="catch-details-drawer"
            onClick={() => setDetailsOpen((prev) => !prev)}
            className="w-full min-h-[40px] flex items-center justify-between text-secondary font-label text-label-md"
          >
            <span>Details &amp; Auto-Fields</span>
            <span className="font-mono text-mono-md">{detailsOpen ? "[-]" : "[+]"}</span>
          </button>

          {detailsOpen && (
            <div id="catch-details-drawer" className="flex flex-col gap-gutter-md">
              {/* Auto Swim Row */}
              <div className="rounded bg-surface-container border border-outline-variant px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm">
                <div className="flex flex-col min-w-0">
                  <span className="font-label text-label-sm text-on-surface-variant uppercase">
                    Auto Swim
                  </span>
                  <span className="font-body text-body-md text-on-surface truncate">
                    {effectiveActiveSession.swim_name || "Unknown Swim"}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setMoveEndInitialTab("move");
                    setMoveEndSheetOpen(true);
                  }}
                  className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container-low text-secondary border border-outline font-label text-label-sm shrink-0"
                >
                  Move
                </button>
              </div>

              {/* Overnight-safe Date + 24h Time */}
              <div className="flex flex-col gap-gutter-xs">
                <div className="flex items-center justify-between gap-gutter-sm">
                  <span className="font-label text-label-sm text-on-surface-variant">
                    Caught Date &amp; 24h Time {!customTimeEnabled ? "(Auto Now)" : "(Custom)"}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      const [d, t] = splitIsoDateAndTime(toLocalIsoMinute());
                      setCatchDate(d);
                      setCatchTime(t);
                      setCustomTimeEnabled(false);
                    }}
                    className="min-h-[36px] px-gutter-sm rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm"
                  >
                    Now
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-gutter-sm">
                  <input
                    type="date"
                    aria-label="Catch date"
                    value={catchDate}
                    onChange={(e) => {
                      setCatchDate(e.target.value);
                      setCustomTimeEnabled(true);
                    }}
                    className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
                  />
                  <input
                    type="time"
                    aria-label="Catch time"
                    value={catchTime}
                    onChange={(e) => {
                      setCatchTime(e.target.value);
                      setCustomTimeEnabled(true);
                    }}
                    className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
                  />
                </div>
              </div>

              {/* Bait & Rig Comboboxes */}
              <div className="grid grid-cols-2 gap-gutter-sm">
                <Combobox
                  label="Bait"
                  icon="tackle-bait"
                  compact
                  value={bait}
                  onChange={setBait}
                  options={knownBaits}
                  placeholder="Optional"
                />
                <Combobox
                  label="Rig"
                  icon="tackle-rig"
                  compact
                  value={rig}
                  onChange={setRig}
                  options={knownRigs}
                  placeholder="Optional"
                />
              </div>

              {/* Fish Description & Notes */}
              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-sm text-on-surface-variant">
                  Fish Description
                </span>
                <input
                  type="text"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="e.g. Dark scaly mirror, split tail"
                  className="min-h-touch-min w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md px-gutter-md border border-outline-variant"
                />
              </label>

              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-sm text-on-surface-variant">Notes</span>
                <textarea
                  rows={2}
                  value={catchNotes}
                  onChange={(e) => setCatchNotes(e.target.value)}
                  placeholder="Spot details, hook hold, conditions..."
                  className="w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md p-gutter-md border border-outline-variant"
                />
              </label>

              {/* Catch Photo Picker (Deferred Upload Online / Defer Hint Offline) */}
              <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm">
                <div className="flex items-center justify-between gap-gutter-sm">
                  <span className="font-label text-label-sm text-on-surface-variant inline-flex items-center gap-gutter-xs">
                    <PixelIcon name="media-camera" size={14} />
                    <span>Catch Photo</span>
                  </span>
                  {selectedPhotoFile && (
                    <button
                      type="button"
                      onClick={() => setSelectedPhotoFile(null)}
                      className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container-low text-danger border border-danger font-label text-label-sm"
                    >
                      Remove
                    </button>
                  )}
                </div>

                {isOfflineMode || effectiveActiveSession.session_id == null ? (
                  <p
                    data-testid="offline-photo-hint"
                    className="font-body text-label-sm text-offline"
                  >
                    Offline — save catch now and attach photo in Edit once online.
                  </p>
                ) : (
                  <>
                    {localPhotoPreview && (
                      <img
                        src={localPhotoPreview}
                        alt="Selected catch photo preview"
                        className="w-full max-h-44 object-cover rounded-sm border border-outline-variant"
                      />
                    )}
                    <label className="min-h-touch-min px-gutter-md rounded bg-surface-container-low text-secondary border border-outline flex items-center justify-center gap-gutter-xs cursor-pointer font-label text-label-sm">
                      <PixelIcon name="media-camera" size={16} />
                      <span>
                        {selectedPhotoFile
                          ? `Ready: ${selectedPhotoFile.name}`
                          : "Upload Catch Photo"}
                      </span>
                      <input
                        type="file"
                        accept="image/*,.heic,.heif"
                        onChange={handlePhotoPick}
                        className="visually-hidden"
                      />
                    </label>
                  </>
                )}
              </div>
            </div>
          )}
        </section>

        {/* 72px Primary CTA: LOG CATCH */}
        <button
          type="submit"
          disabled={isLoggingCatch || isDemoOfflineBlocked}
          className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary transition-transform duration-100 active:scale-[0.98] disabled:opacity-50"
        >
          {isLoggingCatch
            ? "Saving..."
            : isOfflineMode || effectiveActiveSession.session_id == null
              ? "QUEUE CATCH OFFLINE"
              : "LOG CATCH"}
        </button>
      </form>

      {/* Compact Recent Session Catches Strip */}
      <section className="flex flex-col gap-gutter-xs" data-testid="recent-session-catches">
        <div className="flex items-center justify-between">
          <h2 className="font-label text-label-md text-on-surface-variant uppercase">
            Recent Session Catches
          </h2>
          <span className="font-mono text-mono-md text-secondary tabular-nums">
            {totalVisibleCatches} logged
          </span>
        </div>

        {totalVisibleCatches === 0 ? (
          <div className="rounded bg-surface-container-low border border-outline-variant px-gutter-md py-gutter-md text-center">
            <p className="font-body text-body-md text-on-surface-variant">
              No catches logged in this session yet.
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-gutter-xs">
            {/* Offline Queued Catches with Amber QUEUED Pill */}
            {queuedSessionCatches.map((ev) => (
              <button
                key={ev.event_id}
                type="button"
                onClick={openQueueSheet}
                className="w-full rounded bg-surface-container border border-offline px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm text-left active:scale-[0.99]"
              >
                <div className="flex items-center gap-gutter-sm min-w-0 flex-wrap">
                  <span className="font-mono text-mono-lg text-on-surface tabular-nums">
                    {formatWeight(ev.weight_grams, weightUnit, false)}
                  </span>
                  <span className="font-body text-body-md text-on-surface-variant truncate">
                    {ev.carp_type} • {ev.rod}
                  </span>
                </div>
                <div className="flex items-center gap-gutter-xs shrink-0">
                  <span className="px-gutter-sm py-[2px] rounded-sm bg-offline text-on-offline font-label text-label-sm uppercase">
                    QUEUED
                  </span>
                  <span className="font-mono text-mono-md text-secondary tabular-nums">
                    {formatClockTime(ev.caught_at)}
                  </span>
                </div>
              </button>
            ))}

            {/* Synced Session Catches */}
            {syncedCatches.map((c) => (
              <div
                key={c.id}
                className="rounded bg-surface-container border border-outline-variant px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm"
              >
                <div className="flex items-center gap-gutter-sm min-w-0 flex-wrap">
                  <span className="font-mono text-mono-lg text-on-surface tabular-nums">
                    {formatWeight(c.weight_grams, weightUnit, false)}
                  </span>
                  <span className="font-body text-body-md text-on-surface-variant truncate">
                    {c.carp_type} • {c.rod}
                  </span>
                  {c.photo_key && <PixelIcon name="media-camera" size={14} label="Has photo" />}
                </div>
                <div className="flex items-center gap-gutter-xs shrink-0">
                  <span className="font-mono text-mono-md text-secondary tabular-nums">
                    {formatClockTime(c.caught_at)}
                  </span>
                  <button
                    type="button"
                    disabled={isOfflineMode}
                    aria-label={`Edit ${c.carp_type} catch`}
                    onClick={() => setEditingCatch(c)}
                    className="min-w-[40px] min-h-[40px] rounded-sm bg-surface-container-low border border-outline-variant flex items-center justify-center text-secondary disabled:opacity-40"
                  >
                    <PixelIcon name="ui-edit" size={16} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Shared Bankside Sheets */}
      <MoveEndSessionSheet
        open={moveEndSheetOpen}
        onClose={() => setMoveEndSheetOpen(false)}
        initialTab={moveEndInitialTab}
        activeSession={effectiveActiveSession}
        sessionDetail={sessionDetail}
        queuedCatchCount={queuedSessionCatches.length}
        queuedBestGrams={queuedBestGrams}
        swimOptions={getSwimsForLake(effectiveActiveSession.lake_name)}
        onSwitched={(msg) => {
          setFeedback({ tone: isOfflineMode ? "warning" : "success", text: msg });
          void loadActiveSessionDetail();
        }}
        onEnded={(msg) => {
          setFeedback({ tone: isOfflineMode ? "warning" : "success", text: msg });
          setSessionDetail(null);
        }}
      />

      <EditCatchSheet
        open={Boolean(editingCatch)}
        onClose={() => setEditingCatch(null)}
        catchRecord={editingCatch}
        stints={sessionDetail?.stints ?? []}
        knownSwims={getSwimsForLake(effectiveActiveSession.lake_name)}
        knownBaits={knownBaits}
        knownRigs={knownRigs}
        onSaved={(result) => void handleCatchEdited(result)}
        onDeleted={() => void handleCatchDeleted()}
      />

      <EditSessionSheet
        open={editingSessionOpen}
        onClose={() => setEditingSessionOpen(false)}
        session={sessionDetail}
        knownLakes={knownLakes}
        onSaved={(updated) => {
          setSessionDetail(updated);
          setFeedback({ tone: "success", text: `Updated session at ${updated.lake_name}.` });
          void refreshBootstrap();
          notifySessionChanged();
        }}
        onDeleted={() => {
          setSessionDetail(null);
          setFeedback({ tone: "success", text: "Session permanently deleted." });
          void refreshBootstrap();
          notifySessionChanged();
        }}
      />

      <StintMismatchSheet
        open={Boolean(mismatchState)}
        onClose={() => setMismatchState(null)}
        catchRecord={mismatchState?.catchRecord ?? null}
        suggestedStint={mismatchState?.suggestedStint ?? null}
        sessionStints={sessionDetail?.stints ?? []}
        onReassigned={(result) => {
          setFeedback({
            tone: "success",
            text: `Reassigned catch to ${result.catch.swim_name}.`,
          });
          void loadActiveSessionDetail();
          void refreshBootstrap();
          notifySessionChanged();
        }}
        onAdjustTime={(catchToEdit) => {
          setMismatchState(null);
          setEditingCatch(catchToEdit);
        }}
      />
    </div>
  );
}
