import { useState } from "react";
import { useApp } from "../context/AppContext";
import type { OfflineQueueEvent } from "../offline/queueStore";
import { formatShortDateTime } from "../utils/datetime";
import { formatWeight, type WeightUnit } from "../utils/formatting";
import { BottomSheet } from "./BottomSheet";
import { PixelIcon } from "./icons/PixelIcons";

function describeQueuedEvent(
  event: OfflineQueueEvent,
  weightUnit: WeightUnit,
): {
  readonly badgeLabel: string;
  readonly headline: string;
  readonly weightDisplay: string | null;
  readonly subtitle: string;
} {
  const timeLabel = formatShortDateTime(event.timestamp);

  if (event.type === "catch") {
    const locationParts = [event.lake_name, event.swim_name].filter(Boolean);
    const locationPrefix = locationParts.length > 0 ? `${locationParts.join(" • ")} • ` : "";
    return {
      badgeLabel: "Catch",
      weightDisplay: formatWeight(event.weight_grams, weightUnit, false),
      headline: `${event.carp_type} • ${event.rod} Rod`,
      subtitle: `${locationPrefix}${timeLabel}`,
    };
  }
  if (event.type === "start_session") {
    return {
      badgeLabel: "Session",
      weightDisplay: null,
      headline: `Start Session: ${event.lake_name}`,
      subtitle: `${event.swim_name} • ${timeLabel}`,
    };
  }
  if (event.type === "switch_swim") {
    const lakePrefix = event.lake_name ? `${event.lake_name} • ` : "";
    return {
      badgeLabel: "Swim",
      weightDisplay: null,
      headline: `Swim Move: ${event.swim_name}`,
      subtitle: `${lakePrefix}${timeLabel}`,
    };
  }
  const lakeSuffix = event.lake_name ? `: ${event.lake_name}` : "";
  return {
    badgeLabel: "End",
    weightDisplay: null,
    headline: `End Session${lakeSuffix}`,
    subtitle: timeLabel,
  };
}

export function OfflineQueueSheet() {
  const {
    isQueueSheetOpen,
    closeQueueSheet,
    offlineQueue,
    failedSyncReasons,
    isOnline,
    isSyncing,
    syncNow,
    removeQueuedEvent,
    weightUnit,
    setWeightUnit,
  } = useApp();

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const handleClose = () => {
    setConfirmDeleteId(null);
    closeQueueSheet();
  };

  return (
    <BottomSheet
      open={isQueueSheetOpen}
      onClose={handleClose}
      title="Offline Queue"
      icon="status-offline"
      testId="offline-queue-sheet"
      badge={
        <span className="px-gutter-sm py-gutter-xs rounded-sm bg-offline text-on-offline font-label text-label-sm">
          {offlineQueue.length} pending
        </span>
      }
    >
      {/* Context + Inline Unit Toggle */}
      <div className="flex items-center justify-between gap-gutter-sm">
        <p className="font-body text-body-md text-on-surface-variant">
          Saved locally on device until signal returns.
        </p>
        <div
          role="group"
          aria-label="Queue weight unit"
          className="inline-flex items-center rounded-sm bg-surface-container border border-outline-variant p-[3px] gap-[2px] shrink-0"
        >
          <button
            type="button"
            aria-pressed={weightUnit === "lb"}
            onClick={() => setWeightUnit("lb")}
            className={`min-h-[34px] px-gutter-sm rounded-[6px] font-label text-label-sm ${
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
            className={`min-h-[34px] px-gutter-sm rounded-[6px] font-label text-label-sm ${
              weightUnit === "kg"
                ? "bg-primary text-on-primary"
                : "text-on-surface-variant"
            }`}
          >
            kg
          </button>
        </div>
      </div>

      {/* Queued Items List */}
      <div className="flex flex-col gap-gutter-sm" data-testid="offline-queue-list">
        {offlineQueue.length === 0 ? (
          <div className="rounded bg-surface-container border border-outline-variant p-gutter-lg text-center">
            <p className="font-body text-body-md text-on-surface-variant">
              No pending offline items.
            </p>
          </div>
        ) : (
          offlineQueue.map((event) => {
            const info = describeQueuedEvent(event, weightUnit);
            const failureReason = failedSyncReasons[event.event_id];
            const isConfirming = confirmDeleteId === event.event_id;

            return (
              <article
                key={event.event_id}
                className={`rounded bg-surface-container border ${
                  failureReason ? "border-danger" : "border-outline-variant"
                } p-gutter-md flex flex-col gap-gutter-xs`}
              >
                <div className="flex items-start justify-between gap-gutter-sm">
                  <div className="flex flex-col gap-gutter-xs min-w-0">
                    <div className="flex items-center gap-gutter-xs flex-wrap">
                      <span className="px-gutter-sm py-[2px] rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-offline uppercase">
                        {info.badgeLabel}
                      </span>
                      <span className="font-mono text-mono-md text-secondary tabular-nums">
                        {failureReason ? "Sync failed" : "Pending sync"}
                      </span>
                    </div>

                    {info.weightDisplay ? (
                      <>
                        <span className="font-display text-display-lg text-on-surface tabular-nums leading-none">
                          {info.weightDisplay}
                        </span>
                        <span className="font-body text-body-md text-on-surface-variant">
                          {info.headline}
                        </span>
                      </>
                    ) : (
                      <span className="font-title text-title-md text-on-surface">
                        {info.headline}
                      </span>
                    )}

                    <span className="font-mono text-mono-md text-on-surface-variant tabular-nums">
                      {info.subtitle}
                    </span>
                  </div>

                  {isConfirming ? (
                    <div className="flex flex-col gap-gutter-xs shrink-0">
                      <button
                        type="button"
                        onClick={() => {
                          removeQueuedEvent(event.event_id);
                          setConfirmDeleteId(null);
                        }}
                        className="min-h-touch-min px-gutter-sm rounded-sm bg-danger text-on-danger font-label text-label-sm active:scale-[0.98]"
                      >
                        Tap to confirm
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container-low text-on-surface-variant border border-outline-variant font-label text-label-sm"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      aria-label={`Delete queued ${info.badgeLabel.toLowerCase()}`}
                      onClick={() => setConfirmDeleteId(event.event_id)}
                      className="min-w-touch-min min-h-touch-min rounded-sm bg-surface-container-low text-danger border border-outline-variant flex items-center justify-center shrink-0 active:scale-[0.98]"
                    >
                      <PixelIcon name="ui-trash" size={16} />
                    </button>
                  )}
                </div>

                {failureReason && (
                  <p
                    role="alert"
                    className="rounded-sm bg-surface-container-lowest border border-danger px-gutter-sm py-gutter-xs font-body text-label-sm text-danger"
                  >
                    {failureReason}
                  </p>
                )}
              </article>
            );
          })
        )}
      </div>

      {/* Bottom Action Row */}
      <div className="grid grid-cols-2 gap-gutter-sm pt-gutter-xs">
        <button
          type="button"
          onClick={handleClose}
          className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-on-surface border border-outline-variant font-label text-label-md active:scale-[0.98]"
        >
          Dismiss
        </button>
        <button
          type="button"
          disabled={!isOnline || isSyncing || offlineQueue.length === 0}
          onClick={() => void syncNow()}
          className="min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md active:scale-[0.98] disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {isSyncing ? "Syncing..." : "Retry Sync Now"}
        </button>
      </div>
    </BottomSheet>
  );
}
