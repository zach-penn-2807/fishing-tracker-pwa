import { useEffect, useState } from "react";
import {
  apiClient,
  toApiError,
  type CatchDTO,
  type CatchMutationResponse,
  type CatchUpdateRequest,
  type SwimStintDTO,
} from "../../api/client";
import { formatShortDateTime, formatStintRange } from "../../utils/datetime";
import { BottomSheet } from "../BottomSheet";
import { PixelIcon } from "../icons/PixelIcons";

export interface StintMismatchSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly catchRecord: CatchDTO | null;
  readonly suggestedStint: SwimStintDTO | null;
  readonly sessionStints: readonly SwimStintDTO[];
  readonly onReassigned: (result: CatchMutationResponse) => void;
  readonly onAdjustTime: (catchRecord: CatchDTO) => void;
}

export function StintMismatchSheet({
  open,
  onClose,
  catchRecord,
  suggestedStint,
  sessionStints,
  onReassigned,
  onAdjustTime,
}: StintMismatchSheetProps) {
  const [selectedStintId, setSelectedStintId] = useState<number | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    setSelectedStintId(suggestedStint?.id ?? sessionStints[0]?.id ?? null);
    setErrorMessage(null);
  }, [open, suggestedStint, sessionStints]);

  if (!catchRecord) {
    return null;
  }

  // Ensure suggestedStint is always visible even if sessionStints hasn't refetched yet.
  const displayedStints: SwimStintDTO[] =
    suggestedStint && !sessionStints.some((s) => s.id === suggestedStint.id)
      ? [suggestedStint, ...sessionStints]
      : [...sessionStints];

  const chosenStint =
    displayedStints.find((s) => s.id === selectedStintId) ?? suggestedStint ?? null;

  async function handleAssign() {
    if (!catchRecord || !chosenStint || isSubmitting) {
      return;
    }
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const { data, error, response } = await apiClient.PATCH("/api/catches/{catch_id}", {
        params: { path: { catch_id: catchRecord.id } },
        body: { swim_stint_id: chosenStint.id } as CatchUpdateRequest,
      });
      if (error || !data) {
        throw toApiError(response, error);
      }
      onReassigned(data);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to reassign swim stint.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Stint Time Mismatch"
      subtitle={`Catch: ${formatShortDateTime(catchRecord.caught_at)}`}
      icon="status-offline"
      tone="warning"
      testId="stint-mismatch-sheet"
    >
      <p className="font-body text-body-md text-on-surface">
        This catch time falls inside a different swim stint than{" "}
        <span className="text-secondary">{catchRecord.swim_name}</span>. Tap the swim stint it
        belongs to:
      </p>

      {errorMessage && (
        <p
          role="alert"
          className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
        >
          {errorMessage}
        </p>
      )}

      <div
        className="flex flex-col gap-gutter-sm"
        role="radiogroup"
        aria-label="Select swim stint"
      >
        {displayedStints.map((stint) => {
          const isSelected = stint.id === selectedStintId;
          const isTimeMatch = suggestedStint?.id === stint.id;
          return (
            <button
              key={stint.id}
              type="button"
              role="radio"
              aria-checked={isSelected}
              onClick={() => setSelectedStintId(stint.id)}
              className={`min-h-touch-min w-full rounded p-gutter-md flex items-center justify-between gap-gutter-sm text-left transition-transform duration-100 active:scale-[0.98] ${
                isSelected
                  ? "bg-secondary-container border border-primary"
                  : "bg-surface-container border border-outline-variant"
              }`}
            >
              <div className="flex flex-col gap-gutter-xs min-w-0">
                <div className="flex items-center gap-gutter-sm flex-wrap">
                  <span className="font-title text-title-md text-on-surface truncate">
                    {stint.swim_name}
                  </span>
                  {isTimeMatch && (
                    <span className="px-gutter-sm py-[2px] rounded-sm bg-primary text-on-primary font-label text-label-sm uppercase">
                      Time Match
                    </span>
                  )}
                </div>
                <span className="font-mono text-mono-md text-secondary tabular-nums">
                  {formatStintRange(stint.started_at, stint.ended_at ?? null)}
                </span>
              </div>
              {isSelected && <PixelIcon name="ui-check" size={20} />}
            </button>
          );
        })}
      </div>

      <div className="flex flex-col gap-gutter-sm pt-gutter-xs">
        <button
          type="button"
          disabled={!chosenStint || isSubmitting}
          onClick={() => void handleAssign()}
          className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary active:scale-[0.98] disabled:opacity-50"
        >
          {isSubmitting
            ? "Assigning..."
            : chosenStint
              ? `LOG TO ${chosenStint.swim_name.toUpperCase()}`
              : "ASSIGN STINT"}
        </button>

        <button
          type="button"
          disabled={isSubmitting}
          onClick={() => {
            onClose();
            onAdjustTime(catchRecord);
          }}
          className="w-full min-h-touch-min px-gutter-md rounded bg-surface-container text-secondary border border-outline font-label text-label-md active:scale-[0.98]"
        >
          Adjust Catch Time Instead
        </button>
      </div>
    </BottomSheet>
  );
}
