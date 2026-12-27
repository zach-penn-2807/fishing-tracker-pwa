import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import {
  apiClient,
  toApiError,
  uploadCatchPhotoFile,
  type CarpType,
  type CatchDTO,
  type CatchMutationResponse,
  type CatchUpdateRequest,
  type RodPosition,
  type SwimStintDTO,
} from "../../api/client";
import { useApp } from "../../context/AppContext";
import { combineDateAndTime, splitIsoDateAndTime } from "../../utils/datetime";
import { BottomSheet } from "../BottomSheet";
import { Combobox } from "../Combobox";
import { WeightPad } from "../WeightPad";
import { PixelIcon } from "../icons/PixelIcons";

export interface EditCatchSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly catchRecord: CatchDTO | null;
  readonly stints?: readonly SwimStintDTO[];
  readonly knownSwims?: readonly string[];
  readonly knownBaits?: readonly string[];
  readonly knownRigs?: readonly string[];
  readonly onSaved: (result: CatchMutationResponse) => void;
  readonly onDeleted: (catchId: number) => void;
}

const ROD_OPTIONS: readonly { readonly value: RodPosition; readonly icon: "rod-left" | "rod-middle" | "rod-right" }[] = [
  { value: "Left", icon: "rod-left" },
  { value: "Middle", icon: "rod-middle" },
  { value: "Right", icon: "rod-right" },
];

export function EditCatchSheet({
  open,
  onClose,
  catchRecord,
  stints = [],
  knownSwims = [],
  knownBaits = [],
  knownRigs = [],
  onSaved,
  onDeleted,
}: EditCatchSheetProps) {
  const { weightUnit, isOnline, isColdOfflineBoot } = useApp();

  const [carpType, setCarpType] = useState<CarpType>("Mirror");
  const [rod, setRod] = useState<RodPosition>("Middle");
  const [weightGrams, setWeightGrams] = useState<number>(6804);
  const [swimName, setSwimName] = useState("");
  const [swimStintId, setSwimStintId] = useState<number | null>(null);
  const [caughtDate, setCaughtDate] = useState("");
  const [caughtTime, setCaughtTime] = useState("");
  const [bait, setBait] = useState("");
  const [rig, setRig] = useState("");
  const [description, setDescription] = useState("");
  const [notes, setNotes] = useState("");
  const [selectedPhotoFile, setSelectedPhotoFile] = useState<File | null>(null);
  const [localPreviewUrl, setLocalPreviewUrl] = useState<string | null>(null);
  const [removeExistingPhoto, setRemoveExistingPhoto] = useState(false);

  const [deleteArmed, setDeleteArmed] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const offlineLocked = !isOnline || isColdOfflineBoot;

  useEffect(() => {
    if (!open || !catchRecord) {
      return;
    }
    const [d, t] = splitIsoDateAndTime(catchRecord.caught_at);
    setCarpType(catchRecord.carp_type);
    setRod(catchRecord.rod);
    setWeightGrams(catchRecord.weight_grams);
    setSwimName(catchRecord.swim_name);
    setSwimStintId(catchRecord.swim_stint_id ?? null);
    setCaughtDate(d);
    setCaughtTime(t);
    setBait(catchRecord.bait ?? "");
    setRig(catchRecord.rig ?? "");
    setDescription(catchRecord.description ?? "");
    setNotes(catchRecord.notes ?? "");
    setSelectedPhotoFile(null);
    setRemoveExistingPhoto(false);
    setDeleteArmed(false);
    setErrorMessage(null);
  }, [open, catchRecord]);

  useEffect(() => {
    if (!selectedPhotoFile) {
      setLocalPreviewUrl(null);
      return;
    }
    if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
      setLocalPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(selectedPhotoFile);
    setLocalPreviewUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [selectedPhotoFile]);

  if (!catchRecord) {
    return null;
  }

  const handlePhotoChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null;
    event.target.value = "";
    if (!file) {
      return;
    }
    setSelectedPhotoFile(file);
    setRemoveExistingPhoto(false);
  };

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!catchRecord || isSubmitting) {
      return;
    }
    if (offlineLocked) {
      setErrorMessage("Reconnect to save edits to synced catches.");
      return;
    }
    if (weightGrams <= 0) {
      setErrorMessage("Weight must be greater than zero.");
      return;
    }
    const cleanedSwim = swimName.trim();
    if (!cleanedSwim) {
      setErrorMessage("Swim name cannot be empty.");
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      const nextCaughtAt = combineDateAndTime(caughtDate, caughtTime);
      const nextBait = bait.trim() || null;
      const nextRig = rig.trim() || null;
      const nextDesc = description.trim();
      const nextNotes = notes.trim();

      // Build minimal sentinel-safe PATCH body containing ONLY modified fields
      // so backend preserves untouched automated weather/moon/photo columns.
      const patchBody: Partial<CatchUpdateRequest> = {};
      if (carpType !== catchRecord.carp_type) {
        patchBody.carp_type = carpType;
      }
      if (rod !== catchRecord.rod) {
        patchBody.rod = rod;
      }
      if (weightGrams !== catchRecord.weight_grams) {
        patchBody.weight_grams = Math.trunc(weightGrams);
      }
      if (cleanedSwim !== catchRecord.swim_name) {
        patchBody.swim_name = cleanedSwim;
      }
      if (swimStintId !== (catchRecord.swim_stint_id ?? null)) {
        patchBody.swim_stint_id = swimStintId;
      }
      if (nextCaughtAt !== catchRecord.caught_at) {
        patchBody.caught_at = nextCaughtAt;
      }
      if (nextBait !== (catchRecord.bait ?? null)) {
        patchBody.bait = nextBait;
      }
      if (nextRig !== (catchRecord.rig ?? null)) {
        patchBody.rig = nextRig;
      }
      if (nextDesc !== (catchRecord.description ?? "")) {
        patchBody.description = nextDesc;
      }
      if (nextNotes !== (catchRecord.notes ?? "")) {
        patchBody.notes = nextNotes;
      }

      // Deferred non-blocking photo upload on Save
      const extraNotices: string[] = [];
      if (selectedPhotoFile) {
        try {
          const uploaded = await uploadCatchPhotoFile(selectedPhotoFile);
          patchBody.photo_key = uploaded.photo_key;
        } catch (photoErr) {
          const reason =
            photoErr instanceof Error && photoErr.message
              ? photoErr.message
              : "Photo upload failed.";
          extraNotices.push(`Catch changes saved without new photo: ${reason}`);
        }
      } else if (removeExistingPhoto && catchRecord.photo_key) {
        patchBody.remove_photo = true;
      }

      if (Object.keys(patchBody).length === 0) {
        if (extraNotices.length > 0) {
          onSaved({
            catch: catchRecord,
            stint_mismatch: null,
            notices: extraNotices,
            deleted_photos: 0,
          });
        }
        onClose();
        return;
      }

      const { data, error, response } = await apiClient.PATCH("/api/catches/{catch_id}", {
        params: { path: { catch_id: catchRecord.id } },
        body: patchBody as CatchUpdateRequest,
      });
      if (error || !data) {
        throw toApiError(response, error);
      }

      const mergedResult: CatchMutationResponse = {
        ...data,
        notices: [...(data.notices ?? []), ...extraNotices],
      };
      onSaved(mergedResult);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to update catch.");
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleConfirmDelete() {
    if (!catchRecord || isSubmitting || offlineLocked) {
      return;
    }
    setIsSubmitting(true);
    setErrorMessage(null);
    try {
      const { error, response } = await apiClient.DELETE("/api/catches/{catch_id}", {
        params: { path: { catch_id: catchRecord.id } },
      });
      if (error) {
        throw toApiError(response, error);
      }
      onDeleted(catchRecord.id);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to delete catch.");
    } finally {
      setIsSubmitting(false);
    }
  }

  const existingPhotoUrl =
    catchRecord.photo_key && !removeExistingPhoto && !selectedPhotoFile
      ? `/api/photos/${catchRecord.photo_key}`
      : null;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Edit Catch"
      icon="ui-edit"
      testId="edit-catch-sheet"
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
        {/* Carp Type */}
        <div className="grid grid-cols-2 gap-gutter-sm" role="group" aria-label="Edit carp type">
          {(["Mirror", "Common"] as const).map((species) => {
            const active = carpType === species;
            return (
              <button
                key={species}
                type="button"
                aria-pressed={active}
                onClick={() => setCarpType(species)}
                className={`min-h-[56px] px-gutter-md rounded-lg border font-title text-title-md flex items-center justify-center gap-gutter-sm active:scale-[0.98] ${
                  active
                    ? "bg-primary text-on-primary border-primary"
                    : "bg-surface-container text-on-surface border-outline-variant"
                }`}
              >
                <PixelIcon
                  name={species === "Mirror" ? "carp-mirror" : "carp-common"}
                  size={18}
                />
                <span>{species}</span>
              </button>
            );
          })}
        </div>

        {/* Rod */}
        <div className="grid grid-cols-3 gap-gutter-sm" role="group" aria-label="Edit rod">
          {ROD_OPTIONS.map((item) => {
            const active = rod === item.value;
            return (
              <button
                key={item.value}
                type="button"
                aria-pressed={active}
                onClick={() => setRod(item.value)}
                className={`min-h-[56px] rounded border font-title text-title-md flex items-center justify-center gap-gutter-xs active:scale-[0.98] ${
                  active
                    ? "bg-secondary-container text-secondary border-secondary"
                    : "bg-surface-container text-on-surface border-outline-variant"
                }`}
              >
                <PixelIcon name={item.icon} size={16} />
                <span>{item.value}</span>
              </button>
            );
          })}
        </div>

        {/* Weight */}
        <WeightPad
          valueGrams={weightGrams}
          onChangeGrams={setWeightGrams}
          unit={weightUnit}
          label="Catch Weight"
        />

        {/* Overnight-safe Date + 24h Time */}
        <div className="grid grid-cols-2 gap-gutter-sm">
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">Caught Date</span>
            <input
              type="date"
              value={caughtDate}
              onChange={(e) => setCaughtDate(e.target.value)}
              className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
            />
          </label>
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">24h Time</span>
            <input
              type="time"
              value={caughtTime}
              onChange={(e) => setCaughtTime(e.target.value)}
              className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-sm border border-outline-variant"
            />
          </label>
        </div>

        {/* Swim / Stint Selector */}
        {stints.length > 1 ? (
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">Swim Stint</span>
            <select
              value={swimStintId ?? ""}
              onChange={(e) => {
                const nextId = e.target.value ? Number.parseInt(e.target.value, 10) : null;
                setSwimStintId(nextId);
                const found = stints.find((s) => s.id === nextId);
                if (found) {
                  setSwimName(found.swim_name);
                }
              }}
              className="min-h-touch-min w-full rounded bg-surface-container text-on-surface font-body text-body-md px-gutter-md border border-outline-variant"
            >
              {stints.map((st) => (
                <option key={st.id} value={st.id}>
                  {st.swim_name}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <Combobox
            label="Swim"
            icon="swim-peg"
            compact
            value={swimName}
            onChange={setSwimName}
            options={knownSwims}
            placeholder="Swim name"
          />
        )}

        {/* Bait & Rig */}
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

        {/* Description & Notes */}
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
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Spot, hook hold, conditions..."
            className="w-full rounded bg-surface-container text-on-surface placeholder:text-on-surface-variant/60 font-body text-body-md p-gutter-md border border-outline-variant"
          />
        </label>

        {/* Catch Photo Management (Deferred Upload on Save) */}
        <div className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm">
          <div className="flex items-center justify-between gap-gutter-sm">
            <span className="font-label text-label-sm text-on-surface-variant inline-flex items-center gap-gutter-xs">
              <PixelIcon name="media-camera" size={14} />
              <span>Catch Photo</span>
            </span>
            {(existingPhotoUrl || selectedPhotoFile) && (
              <button
                type="button"
                onClick={() => {
                  setSelectedPhotoFile(null);
                  setRemoveExistingPhoto(true);
                }}
                className="min-h-[36px] px-gutter-sm rounded-sm bg-surface-container-low text-danger border border-danger font-label text-label-sm"
              >
                Remove Photo
              </button>
            )}
          </div>

          {localPreviewUrl && (
            <img
              src={localPreviewUrl}
              alt="Selected new catch photo preview"
              className="w-full max-h-44 object-cover rounded-sm border border-outline-variant"
            />
          )}
          {existingPhotoUrl && (
            <img
              src={existingPhotoUrl}
              alt="Current attached catch photo"
              className="w-full max-h-44 object-cover rounded-sm border border-outline-variant"
            />
          )}

          {offlineLocked ? (
            <p className="font-body text-label-sm text-offline">
              Offline — attach or replace photos once back online.
            </p>
          ) : (
            <label className="min-h-touch-min px-gutter-md rounded bg-surface-container-low text-secondary border border-outline flex items-center justify-center gap-gutter-xs cursor-pointer font-label text-label-sm">
              <PixelIcon name="ui-upload" size={16} />
              <span>
                {selectedPhotoFile
                  ? `Selected: ${selectedPhotoFile.name}`
                  : existingPhotoUrl
                    ? "Replace Catch Photo"
                    : "Attach Catch Photo"}
              </span>
              <input
                type="file"
                accept="image/*,.heic,.heif"
                onChange={handlePhotoChange}
                className="visually-hidden"
              />
            </label>
          )}
        </div>

        {/* Save CTA */}
        <button
          type="submit"
          disabled={isSubmitting || offlineLocked}
          className="w-full min-h-cta-height px-gutter-xl rounded-lg bg-primary text-on-primary font-headline text-headline-md uppercase flex items-center justify-center border border-primary active:scale-[0.98] disabled:opacity-50"
        >
          {isSubmitting ? "Saving..." : "SAVE CATCH"}
        </button>

        {/* Separated Two-Step Delete Zone */}
        <div className="pt-gutter-md border-t border-outline-variant flex flex-col gap-gutter-sm">
          {deleteArmed && (
            <div className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm">
              <p className="font-body text-body-md text-danger">
                Tap Confirm Delete to permanently remove this catch and its photo.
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
              <span>{deleteArmed ? "Confirm Delete" : "Delete Catch"}</span>
            </button>
          </div>
        </div>
      </form>
    </BottomSheet>
  );
}
