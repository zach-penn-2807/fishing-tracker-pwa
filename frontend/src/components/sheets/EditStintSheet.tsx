import { useEffect, useState, type FormEvent } from "react";
import {
  apiClient,
  toApiError,
  type StintDeleteResponse,
  type SwimStintDTO,
  type SwimStintUpdateRequest,
} from "../../api/client";
import { useApp } from "../../context/AppContext";
import { combineDateAndTime, splitIsoDateAndTime } from "../../utils/datetime";
import { BottomSheet } from "../BottomSheet";
import { Combobox } from "../Combobox";
import { PixelIcon } from "../icons/PixelIcons";

export interface EditStintSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly stint: SwimStintDTO | null;
  readonly knownSwims?: readonly string[];
  readonly onSaved: (updated: SwimStintDTO) => void;
  readonly onDeleted: (result: StintDeleteResponse) => void;
}

export function EditStintSheet({
  open,
  onClose,
  stint,
  knownSwims = [],
  onSaved,
  onDeleted,
}: EditStintSheetProps) {
  const { isOnline, isColdOfflineBoot } = useApp();

  const [swimName, setSwimName] = useState("");
  const [startDate, setStartDate] = useState("");
  const [startTime, setStartTime] = useState("");
  const [hasEndTime, setHasEndTime] = useState(false);
  const [endDate, setEndDate] = useState("");
  const [endTime, setEndTime] = useState("");
  const [deleteArmed, setDeleteArmed] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const offlineLocked = !isOnline || isColdOfflineBoot;

  useEffect(() => {
    if (!open || !stint) {
      return;
    }
    const [sd, st] = splitIsoDateAndTime(stint.started_at);
    setSwimName(stint.swim_name);
    setStartDate(sd);
    setStartTime(st);
    if (stint.ended_at) {
      const [ed, et] = splitIsoDateAndTime(stint.ended_at);
      setHasEndTime(true);
      setEndDate(ed);
      setEndTime(et);
    } else {
      const [ed, et] = splitIsoDateAndTime(null);
      setHasEndTime(false);
      setEndDate(ed);
      setEndTime(et);
    }
    setDeleteArmed(false);
    setErrorMessage(null);
  }, [open, stint]);

  if (!stint) {
    return null;
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!stint || isSubmitting) {
      return;
    }
    if (offlineLocked) {
      setErrorMessage("Reconnect to edit synced swim stints.");
      return;
    }
    const cleanedSwim = swimName.trim();
    if (!cleanedSwim) {
      setErrorMessage("Swim name cannot be empty.");
      return;
    }

    const nextStart = combineDateAndTime(startDate, startTime);
    const nextEnd = hasEndTime ? combineDateAndTime(endDate, endTime) : null;

    const patchBody: SwimStintUpdateRequest = {};
    if (cleanedSwim !== stint.swim_name) {
      patchBody.swim_name = cleanedSwim;
    }
    if (nextStart !== stint.started_at) {
      patchBody.started_at = nextStart;
    }
    if (nextEnd !== (stint.ended_at ?? null)) {
      patchBody.ended_at = nextEnd;
    }

    if (Object.keys(patchBody).length === 0) {
      onClose();
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const { data, error, response } = await apiClient.PATCH("/api/stints/{stint_id}", {
        params: { path: { stint_id: stint.id } },
        body: patchBody,
      });
      if (error || !data) {
        throw toApiError(response, error);
      }
      onSaved(data);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to update swim stint.");
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleConfirmDelete() {
    if (!stint || isSubmitting || offlineLocked) {
      return;
    }
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const { data, error, response } = await apiClient.DELETE("/api/stints/{stint_id}", {
        params: { path: { stint_id: stint.id } },
      });
      if (error || !data) {
        throw toApiError(response, error);
      }
      onDeleted(data);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to delete swim stint.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Edit Stint"
      icon="swim-peg"
      testId="edit-stint-sheet"
    >
      {errorMessage && (
        <p
          role="alert"
          className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
        >
          {errorMessage}
        </p>
      )}

      <form onSubmit={handleSave} noValidate className="flex flex-col gap-gutter-md">
        <Combobox
          label="Swim / Peg Name"
          icon="swim-peg"
          required
          value={swimName}
          onChange={setSwimName}
          options={knownSwims}
          placeholder="Select or type swim"
        />

        <div className="grid grid-cols-2 gap-gutter-sm">
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">Start Date</span>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
            />
          </label>
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">
              Start Time (24h)
            </span>
            <input
              type="time"
              value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
              className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
            />
          </label>
        </div>

        <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm">
          <div className="flex items-center justify-between gap-gutter-sm">
            <span className="font-label text-label-sm text-on-surface-variant">Stint Status</span>
            {hasEndTime ? (
              <button
                type="button"
                onClick={() => setHasEndTime(false)}
                className="min-h-[36px] px-gutter-sm rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm"
              >
                Reopen Stint
              </button>
            ) : (
              <span className="font-mono text-mono-md text-primary tabular-nums">ACTIVE STINT</span>
            )}
          </div>

          {hasEndTime && (
            <div className="grid grid-cols-2 gap-gutter-sm">
              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-sm text-on-surface-variant">End Date</span>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  className="min-h-touch-min w-full rounded bg-surface-container-low text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
                />
              </label>
              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-sm text-on-surface-variant">
                  End Time (24h)
                </span>
                <input
                  type="time"
                  value={endTime}
                  onChange={(e) => setEndTime(e.target.value)}
                  className="min-h-touch-min w-full rounded bg-surface-container-low text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
                />
              </label>
            </div>
          )}
        </div>

        <button
          type="submit"
          disabled={isSubmitting || offlineLocked}
          className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary active:scale-[0.98] disabled:opacity-50"
        >
          {isSubmitting ? "Saving..." : "SAVE STINT"}
        </button>

        {/* Separated Two-Step Delete Zone */}
        <div className="pt-gutter-md border-t border-outline-variant flex flex-col gap-gutter-sm">
          {deleteArmed && (
            <div className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm">
              <p className="font-body text-body-md text-danger">
                Tap Confirm Delete to remove this stint and any catches logged in it. Deleting the
                active stint reopens the previous swim.
              </p>
            </div>
          )}

          <div className="flex items-center gap-gutter-sm">
            {deleteArmed && (
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => setDeleteArmed(false)}
                className="flex-1 min-h-touch-min px-gutter-md rounded bg-surface-container text-on-surface border border-outline-variant font-label text-label-md"
              >
                Cancel
              </button>
            )}
            <button
              type="button"
              disabled={isSubmitting || offlineLocked}
              onClick={() => {
                if (deleteArmed) {
                  void handleConfirmDelete();
                } else {
                  setDeleteArmed(true);
                }
              }}
              className={`flex-1 min-h-touch-min px-gutter-md rounded font-label text-label-md flex items-center justify-center gap-gutter-xs active:scale-[0.98] disabled:opacity-50 ${
                deleteArmed
                  ? "bg-danger text-on-danger border border-danger"
                  : "bg-surface-container-low text-danger border border-danger"
              }`}
            >
              <PixelIcon name="ui-trash" size={16} />
              <span>{deleteArmed ? "Confirm Delete" : "Delete Stint"}</span>
            </button>
          </div>
        </div>
      </form>
    </BottomSheet>
  );
}
