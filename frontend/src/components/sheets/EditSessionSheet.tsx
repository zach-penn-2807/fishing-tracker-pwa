import { useEffect, useState, type FormEvent } from "react";
import {
  apiClient,
  toApiError,
  type SessionDetailDTO,
  type SessionUpdateRequest,
} from "../../api/client";
import { useApp } from "../../context/AppContext";
import { combineDateAndTime, splitIsoDateAndTime } from "../../utils/datetime";
import { BottomSheet } from "../BottomSheet";
import { Combobox } from "../Combobox";
import { PixelIcon } from "../icons/PixelIcons";

export interface EditableSessionRecord {
  readonly id: number;
  readonly lake_name: string;
  readonly start_time: string;
  readonly end_time?: string | null;
  readonly notes?: string;
}

export interface EditSessionSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly session: EditableSessionRecord | null;
  readonly knownLakes?: readonly string[];
  readonly onSaved: (updated: SessionDetailDTO) => void;
  readonly onDeleted: (sessionId: number) => void;
}

export function EditSessionSheet({
  open,
  onClose,
  session,
  knownLakes = [],
  onSaved,
  onDeleted,
}: EditSessionSheetProps) {
  const { isOnline, isColdOfflineBoot } = useApp();

  const [lakeName, setLakeName] = useState("");
  const [startDate, setStartDate] = useState("");
  const [startTime, setStartTime] = useState("");
  const [hasEndTime, setHasEndTime] = useState(false);
  const [endDate, setEndDate] = useState("");
  const [endTime, setEndTime] = useState("");
  const [notes, setNotes] = useState("");
  const [deleteArmed, setDeleteArmed] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const offlineLocked = !isOnline || isColdOfflineBoot;

  useEffect(() => {
    if (!open || !session) {
      return;
    }
    const [sd, st] = splitIsoDateAndTime(session.start_time);
    setLakeName(session.lake_name);
    setStartDate(sd);
    setStartTime(st);
    if (session.end_time) {
      const [ed, et] = splitIsoDateAndTime(session.end_time);
      setHasEndTime(true);
      setEndDate(ed);
      setEndTime(et);
    } else {
      const [ed, et] = splitIsoDateAndTime(null);
      setHasEndTime(false);
      setEndDate(ed);
      setEndTime(et);
    }
    setNotes(session.notes ?? "");
    setDeleteArmed(false);
    setErrorMessage(null);
  }, [open, session]);

  if (!session) {
    return null;
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || isSubmitting) {
      return;
    }
    if (offlineLocked) {
      setErrorMessage("Reconnect to edit synced sessions.");
      return;
    }
    const cleanedLake = lakeName.trim();
    if (!cleanedLake) {
      setErrorMessage("Lake name cannot be empty.");
      return;
    }

    const nextStart = combineDateAndTime(startDate, startTime);
    const nextEnd = hasEndTime ? combineDateAndTime(endDate, endTime) : null;
    const nextNotes = notes.trim();

    const patchBody: SessionUpdateRequest = {};
    if (cleanedLake !== session.lake_name) {
      patchBody.lake_name = cleanedLake;
    }
    if (nextStart !== session.start_time) {
      patchBody.start_time = nextStart;
    }
    if (nextEnd !== (session.end_time ?? null)) {
      patchBody.end_time = nextEnd;
    }
    if (nextNotes !== (session.notes ?? "")) {
      patchBody.notes = nextNotes;
    }

    if (Object.keys(patchBody).length === 0) {
      onClose();
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const { data, error, response } = await apiClient.PATCH("/api/sessions/{session_id}", {
        params: { path: { session_id: session.id } },
        body: patchBody,
      });
      if (error || !data) {
        throw toApiError(response, error);
      }
      onSaved(data);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to update session.");
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleConfirmDelete() {
    if (!session || isSubmitting || offlineLocked) {
      return;
    }
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const { error, response } = await apiClient.DELETE("/api/sessions/{session_id}", {
        params: { path: { session_id: session.id } },
      });
      if (error) {
        throw toApiError(response, error);
      }
      onDeleted(session.id);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to delete session.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Edit Session"
      icon="ui-edit"
      testId="edit-session-sheet"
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
          label="Lake"
          icon="lake-pin"
          required
          value={lakeName}
          onChange={setLakeName}
          options={knownLakes}
          placeholder="Select or type lake"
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

        {/* End Time / Reopen Session */}
        <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm">
          <div className="flex items-center justify-between gap-gutter-sm">
            <span className="font-label text-label-sm text-on-surface-variant">Session Status</span>
            {hasEndTime ? (
              <button
                type="button"
                onClick={() => setHasEndTime(false)}
                className="min-h-[36px] px-gutter-sm rounded-sm bg-secondary-container text-secondary border border-secondary font-label text-label-sm"
              >
                Reopen Session
              </button>
            ) : (
              <span className="font-mono text-mono-md text-primary tabular-nums">
                ACTIVE SESSION
              </span>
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

        <label className="flex flex-col gap-gutter-xs">
          <span className="font-label text-label-sm text-on-surface-variant">Session Notes</span>
          <textarea
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Weather, tactics, lake notes..."
            className="w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md p-gutter-md border border-outline-variant"
          />
        </label>

        <button
          type="submit"
          disabled={isSubmitting || offlineLocked}
          className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary active:scale-[0.98] disabled:opacity-50"
        >
          {isSubmitting ? "Saving..." : "SAVE SESSION"}
        </button>

        {/* Separated Two-Step Delete Zone */}
        <div className="pt-gutter-md border-t border-outline-variant flex flex-col gap-gutter-sm">
          {deleteArmed && (
            <div className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm">
              <p className="font-body text-body-md text-danger">
                Tap Confirm Delete to permanently remove this session, all swim stints, catches, and
                photos.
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
              <span>{deleteArmed ? "Confirm Delete" : "Delete Session"}</span>
            </button>
          </div>
        </div>
      </form>
    </BottomSheet>
  );
}
