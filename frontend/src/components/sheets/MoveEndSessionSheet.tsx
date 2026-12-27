import { useEffect, useState, type FormEvent } from "react";
import { apiClient, toApiError, type SessionDetailDTO } from "../../api/client";
import { useApp } from "../../context/AppContext";
import {
  createEndSessionEvent,
  createSwitchSwimEvent,
  type DerivedOfflineSession,
} from "../../offline/queueStore";
import {
  combineDateAndTime,
  formatClockTime,
  splitIsoDateAndTime,
  toLocalIsoMinute,
} from "../../utils/datetime";
import { formatDuration, formatWeight } from "../../utils/formatting";
import { BottomSheet } from "../BottomSheet";
import { Combobox } from "../Combobox";
import { PixelIcon } from "../icons/PixelIcons";

export interface MoveEndSessionSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly initialTab?: "move" | "end";
  readonly activeSession: DerivedOfflineSession | null;
  readonly sessionDetail: SessionDetailDTO | null;
  readonly queuedCatchCount?: number;
  readonly queuedBestGrams?: number | null;
  readonly swimOptions: readonly string[];
  readonly onSwitched: (message: string) => void;
  readonly onEnded: (message: string) => void;
}

export function MoveEndSessionSheet({
  open,
  onClose,
  initialTab = "move",
  activeSession,
  sessionDetail,
  queuedCatchCount = 0,
  queuedBestGrams = null,
  swimOptions,
  onSwitched,
  onEnded,
}: MoveEndSessionSheetProps) {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    enqueueOfflineEvent,
    refreshBootstrap,
    notifySessionChanged,
  } = useApp();

  const [tab, setTab] = useState<"move" | "end">(initialTab);
  const [newSwim, setNewSwim] = useState("");
  const [switchDate, setSwitchDate] = useState("");
  const [switchTime, setSwitchTime] = useState("");
  const [endDate, setEndDate] = useState("");
  const [endTime, setEndTime] = useState("");
  const [finalNotes, setFinalNotes] = useState("");
  const [endArmed, setEndArmed] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const isOfflineAction =
    !isOnline || isColdOfflineBoot || activeSession?.session_id == null;
  const isDemoOfflineBlocked = isOfflineAction && Boolean(bootstrap?.is_demo_mode);

  useEffect(() => {
    if (!open) {
      return;
    }
    const [nowDate, nowTime] = splitIsoDateAndTime(toLocalIsoMinute());
    setTab(initialTab);
    setNewSwim("");
    setSwitchDate(nowDate);
    setSwitchTime(nowTime);
    setEndDate(nowDate);
    setEndTime(nowTime);
    setFinalNotes(sessionDetail?.notes ?? "");
    setEndArmed(false);
    setErrorMessage(null);
  }, [open, initialTab, sessionDetail?.notes]);

  if (!activeSession) {
    return null;
  }

  const catchesList = sessionDetail?.catches ?? [];
  const totalCatches = catchesList.length + queuedCatchCount;
  const syncedBest = catchesList.reduce<number | null>(
    (best, c) => (best == null || c.weight_grams > best ? c.weight_grams : best),
    null,
  );
  const bestGrams =
    syncedBest != null && queuedBestGrams != null
      ? Math.max(syncedBest, queuedBestGrams)
      : (syncedBest ?? queuedBestGrams ?? null);
  const stintCount = Math.max(1, sessionDetail?.stints?.length ?? 1);
  const currentStintStart =
    sessionDetail?.active_stint?.started_at ?? activeSession.start_time;

  const setSwitchToNow = () => {
    const [d, t] = splitIsoDateAndTime(toLocalIsoMinute());
    setSwitchDate(d);
    setSwitchTime(t);
  };

  const setEndToNow = () => {
    const [d, t] = splitIsoDateAndTime(toLocalIsoMinute());
    setEndDate(d);
    setEndTime(t);
  };

  async function handleMoveSwim(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeSession || isSubmitting) {
      return;
    }
    const cleanedSwim = newSwim.trim();
    if (!cleanedSwim) {
      setErrorMessage("Enter or pick a new swim name.");
      return;
    }
    if (isDemoOfflineBlocked) {
      setErrorMessage("Offline swim moves are only available in Live/Test mode.");
      return;
    }

    const switchedAt = combineDateAndTime(switchDate, switchTime);
    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      if (isOfflineAction || activeSession.session_id == null) {
        enqueueOfflineEvent(
          createSwitchSwimEvent({
            lakeName: activeSession.lake_name,
            swimName: cleanedSwim,
            switchedAt,
          }),
        );
        onSwitched(`Queued swim move to ${cleanedSwim} (syncs when online).`);
        onClose();
        return;
      }

      const { error, response } = await apiClient.POST(
        "/api/sessions/{session_id}/stints/switch",
        {
          params: { path: { session_id: activeSession.session_id } },
          body: {
            new_swim_name: cleanedSwim,
            switched_at: switchedAt,
          },
        },
      );
      if (error) {
        throw toApiError(response, error);
      }
      await refreshBootstrap();
      notifySessionChanged();
      onSwitched(`Moved to ${cleanedSwim}.`);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to switch swim.");
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleConfirmEndSession() {
    if (!activeSession || isSubmitting) {
      return;
    }
    if (isDemoOfflineBlocked) {
      setErrorMessage("Offline session close is only available in Live/Test mode.");
      return;
    }

    const endedAt = combineDateAndTime(endDate, endTime);
    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      if (isOfflineAction || activeSession.session_id == null) {
        enqueueOfflineEvent(
          createEndSessionEvent({
            lakeName: activeSession.lake_name,
            endTime: endedAt,
          }),
        );
        onEnded(`Queued end session for ${activeSession.lake_name} (syncs when online).`);
        onClose();
        return;
      }

      // Save modified wrap-up notes via PATCH right before /end (zero backend/OpenAPI changes).
      const originalNotes = sessionDetail?.notes ?? "";
      const trimmedNotes = finalNotes.trim();
      if (trimmedNotes !== originalNotes.trim()) {
        const patchRes = await apiClient.PATCH("/api/sessions/{session_id}", {
          params: { path: { session_id: activeSession.session_id } },
          body: { notes: trimmedNotes },
        });
        if (patchRes.error) {
          throw toApiError(patchRes.response, patchRes.error);
        }
      }

      const { error, response } = await apiClient.POST(
        "/api/sessions/{session_id}/end",
        {
          params: { path: { session_id: activeSession.session_id } },
          body: { end_time: endedAt },
        },
      );
      if (error) {
        throw toApiError(response, error);
      }

      await refreshBootstrap();
      notifySessionChanged();
      onEnded(`Ended session at ${activeSession.lake_name}.`);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to end session.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Session Action"
      icon="ui-move-swim"
      testId="move-end-session-sheet"
    >
      {/* Two-Path Segmented Switcher */}
      <div
        role="tablist"
        aria-label="Choose session action"
        className="grid grid-cols-2 gap-gutter-sm p-gutter-xs rounded bg-surface-container-lowest border border-outline-variant"
      >
        <button
          type="button"
          role="tab"
          aria-selected={tab === "move"}
          onClick={() => {
            setTab("move");
            setEndArmed(false);
            setErrorMessage(null);
          }}
          className={`min-h-touch-min px-gutter-sm rounded-sm font-label text-label-md transition-colors duration-100 ${
            tab === "move"
              ? "bg-secondary-container text-secondary border border-secondary"
              : "text-on-surface-variant border border-transparent"
          }`}
        >
          Move Swim
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "end"}
          onClick={() => {
            setTab("end");
            setErrorMessage(null);
          }}
          className={`min-h-touch-min px-gutter-sm rounded-sm font-label text-label-md transition-colors duration-100 ${
            tab === "end"
              ? "bg-secondary-container text-secondary border border-secondary"
              : "text-on-surface-variant border border-transparent"
          }`}
        >
          End Session
        </button>
      </div>

      {errorMessage && (
        <p
          role="alert"
          className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
        >
          {errorMessage}
        </p>
      )}

      {tab === "move" ? (
        <form onSubmit={handleMoveSwim} noValidate className="flex flex-col gap-gutter-md">
          <div className="rounded bg-surface-container border border-outline-variant px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm">
            <div className="flex flex-col min-w-0">
              <span className="font-label text-label-sm text-on-surface-variant uppercase">
                Current Stint
              </span>
              <span className="font-title text-title-md text-on-surface truncate">
                {activeSession.swim_name || "No swim set"}
              </span>
            </div>
            <span className="font-mono text-mono-md text-secondary tabular-nums shrink-0">
              Since {formatClockTime(currentStintStart)}
            </span>
          </div>

          <Combobox
            label="New Swim / Peg"
            icon="swim-peg"
            name="new_swim_name"
            required
            value={newSwim}
            onChange={(val) => {
              setNewSwim(val);
              if (errorMessage) setErrorMessage(null);
            }}
            options={swimOptions}
            placeholder="e.g. Point Swim, The Snags"
          />

          <div className="flex flex-col gap-gutter-xs">
            <div className="flex items-center justify-between">
              <span className="font-label text-label-md text-on-surface-variant">
                Switch Time (24h)
              </span>
              <button
                type="button"
                onClick={setSwitchToNow}
                className="min-h-[36px] px-gutter-sm rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm"
              >
                Now
              </button>
            </div>
            <div className="grid grid-cols-2 gap-gutter-sm">
              <input
                type="date"
                aria-label="Switch date"
                value={switchDate}
                onChange={(e) => setSwitchDate(e.target.value)}
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
              />
              <input
                type="time"
                aria-label="Switch time"
                value={switchTime}
                onChange={(e) => setSwitchTime(e.target.value)}
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={isSubmitting || isDemoOfflineBlocked}
            className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary active:scale-[0.98] disabled:opacity-50"
          >
            {isSubmitting
              ? "Moving..."
              : isOfflineAction
                ? "QUEUE SWIM MOVE"
                : "SWITCH SWIM"}
          </button>
        </form>
      ) : (
        <div className="flex flex-col gap-gutter-md">
          {/* Session Summary Card */}
          <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm">
            <div className="flex items-center justify-between gap-gutter-sm">
              <span className="font-headline text-headline-md text-on-surface truncate">
                {activeSession.lake_name}
              </span>
              <span className="font-mono text-mono-lg text-secondary tabular-nums shrink-0">
                {formatDuration(activeSession.start_time)}
              </span>
            </div>
            <div className="grid grid-cols-3 gap-gutter-sm pt-gutter-xs border-t border-outline-variant">
              <div className="flex flex-col">
                <span className="font-label text-label-sm text-on-surface-variant">Catches</span>
                <span className="font-mono text-mono-md text-primary tabular-nums">
                  {totalCatches} Carp
                </span>
              </div>
              <div className="flex flex-col">
                <span className="font-label text-label-sm text-on-surface-variant">Best</span>
                <span className="font-mono text-mono-md text-on-surface tabular-nums">
                  {bestGrams != null ? formatWeight(bestGrams, weightUnit, false) : "—"}
                </span>
              </div>
              <div className="flex flex-col">
                <span className="font-label text-label-sm text-on-surface-variant">Swims</span>
                <span className="font-mono text-mono-md text-on-surface tabular-nums">
                  {stintCount} {stintCount === 1 ? "Stint" : "Stints"}
                </span>
              </div>
            </div>
          </div>

          {/* End Time */}
          <div className="flex flex-col gap-gutter-xs">
            <div className="flex items-center justify-between">
              <span className="font-label text-label-md text-on-surface-variant">
                End Time (24h)
              </span>
              <button
                type="button"
                onClick={setEndToNow}
                className="min-h-[36px] px-gutter-sm rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm"
              >
                Now
              </button>
            </div>
            <div className="grid grid-cols-2 gap-gutter-sm">
              <input
                type="date"
                aria-label="End date"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
              />
              <input
                type="time"
                aria-label="End time"
                value={endTime}
                onChange={(e) => setEndTime(e.target.value)}
                className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
              />
            </div>
          </div>

          {/* Final Session Notes (online via PATCH before /end; disabled offline with clear hint) */}
          <div className="flex flex-col gap-gutter-xs">
            <label
              htmlFor="final-session-notes"
              className="font-label text-label-md text-on-surface-variant"
            >
              Final Session Notes
            </label>
            {isOfflineAction ? (
              <p className="rounded bg-surface-container border border-outline-variant px-gutter-md py-gutter-sm font-body text-label-sm text-on-surface-variant">
                Edit session notes once back online.
              </p>
            ) : (
              <textarea
                id="final-session-notes"
                rows={2}
                value={finalNotes}
                onChange={(e) => setFinalNotes(e.target.value)}
                placeholder="Wrap-up notes (e.g. fish moved onto far margin at dusk)"
                className="w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md p-gutter-md border border-outline-variant"
              />
            )}
          </div>

          {/* Two-Step Destructive End Session Zone */}
          <div className="pt-gutter-sm border-t border-outline-variant flex flex-col gap-gutter-sm">
            {endArmed && (
              <div className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm">
                <p className="font-body text-body-md text-danger">
                  Tap Confirm End Session to close this trip and its current swim stint.
                </p>
              </div>
            )}

            {endArmed ? (
              <div className="flex items-center gap-gutter-sm">
                <button
                  type="button"
                  disabled={isSubmitting}
                  onClick={() => setEndArmed(false)}
                  className="flex-1 min-h-cta-height px-gutter-md rounded-lg bg-surface-container text-on-surface border border-outline-variant font-label text-label-md"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={isSubmitting || isDemoOfflineBlocked}
                  onClick={() => void handleConfirmEndSession()}
                  className="flex-1 min-h-cta-height px-gutter-md rounded-lg bg-danger text-on-danger border border-danger font-headline text-title-md uppercase flex items-center justify-center gap-gutter-xs active:scale-[0.98] disabled:opacity-50"
                >
                  <PixelIcon name="ui-stop" size={18} />
                  <span>{isSubmitting ? "Ending..." : "CONFIRM END SESSION"}</span>
                </button>
              </div>
            ) : (
              <button
                type="button"
                disabled={isSubmitting || isDemoOfflineBlocked}
                onClick={() => setEndArmed(true)}
                className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-surface-container-low text-danger border border-danger font-headline text-headline-md uppercase flex items-center justify-center gap-gutter-sm active:scale-[0.98] disabled:opacity-50"
              >
                <PixelIcon name="ui-stop" size={18} />
                <span>END SESSION</span>
              </button>
            )}
          </div>
        </div>
      )}
    </BottomSheet>
  );
}
