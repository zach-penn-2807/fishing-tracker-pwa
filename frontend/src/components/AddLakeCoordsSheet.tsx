import { useEffect, useState, type FormEvent } from "react";
import { apiClient, toApiError, type LakeLocationDTO } from "../api/client";
import { useApp } from "../context/AppContext";
import { BottomSheet } from "./BottomSheet";

export interface AddLakeCoordsSheetProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly initialLakeName?: string;
  readonly lockLakeName?: boolean;
  readonly initialLatitude?: number | null;
  readonly initialLongitude?: number | null;
  readonly onSaved: (saved: LakeLocationDTO) => void;
}

type CoordsMode = "postcode" | "manual";

function formatApproxCoords(latitude: number, longitude: number): string {
  const latDir = latitude >= 0 ? "N" : "S";
  const lonDir = longitude >= 0 ? "E" : "W";
  return `${Math.abs(latitude).toFixed(2)}° ${latDir}, ${Math.abs(longitude).toFixed(2)}° ${lonDir} • ~1 km`;
}

/**
 * Shared lake coordinates bottom sheet (reusable by Phase 16 ConditionsTab and Phase 19 MoreTab).
 *
 * Supports UK outward/full postcode lookup (PUT /api/lakes/locations/postcode) and manual
 * approximate latitude/longitude entry (PUT /api/lakes/locations/manual), both rounded to
 * ~1.1 km (2 decimal places) on the backend for swim privacy.
 */
export function AddLakeCoordsSheet({
  open,
  onClose,
  initialLakeName = "",
  lockLakeName = false,
  initialLatitude = null,
  initialLongitude = null,
  onSaved,
}: AddLakeCoordsSheetProps) {
  const { isOnline, isColdOfflineBoot } = useApp();

  const [mode, setMode] = useState<CoordsMode>("postcode");
  const [lakeName, setLakeName] = useState("");
  const [postcode, setPostcode] = useState("");
  const [latitudeText, setLatitudeText] = useState("");
  const [longitudeText, setLongitudeText] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const offlineLocked = !isOnline || isColdOfflineBoot;
  const isEditingExisting = initialLatitude != null && initialLongitude != null;

  useEffect(() => {
    if (!open) {
      return;
    }
    setLakeName(initialLakeName);
    setPostcode("");
    setLatitudeText(
      initialLatitude != null && Number.isFinite(initialLatitude)
        ? String(initialLatitude)
        : "",
    );
    setLongitudeText(
      initialLongitude != null && Number.isFinite(initialLongitude)
        ? String(initialLongitude)
        : "",
    );
    setMode(isEditingExisting ? "manual" : "postcode");
    setErrorMessage(null);
  }, [open, initialLakeName, initialLatitude, initialLongitude, isEditingExisting]);

  const parsedLat = Number(latitudeText.trim());
  const parsedLon = Number(longitudeText.trim());
  const hasValidManualNumbers =
    latitudeText.trim() !== "" &&
    longitudeText.trim() !== "" &&
    Number.isFinite(parsedLat) &&
    Number.isFinite(parsedLon) &&
    parsedLat >= -90 &&
    parsedLat <= 90 &&
    parsedLon >= -180 &&
    parsedLon <= 180;

  const previewText =
    mode === "postcode"
      ? postcode.trim()
        ? `${postcode.trim().toUpperCase()} • ~1 km privacy radius`
        : "Enter UK outward or full postcode"
      : hasValidManualNumbers
        ? formatApproxCoords(parsedLat, parsedLon)
        : "Enter valid latitude (-90..90) & longitude (-180..180)";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }
    if (offlineLocked) {
      setErrorMessage("Reconnect to save or look up lake coordinates.");
      return;
    }
    const cleanLake = lakeName.trim();
    if (!cleanLake) {
      setErrorMessage("Please enter a lake name.");
      return;
    }

    setErrorMessage(null);
    if (mode === "postcode") {
      const cleanPostcode = postcode.trim();
      if (!cleanPostcode) {
        setErrorMessage("Please enter a UK outward or full postcode (e.g. MK7).");
        return;
      }
      setIsSubmitting(true);
      try {
        const { data, error, response } = await apiClient.PUT("/api/lakes/locations/postcode", {
          body: { lake: cleanLake, postcode: cleanPostcode },
        });
        if (error || !data) {
          throw toApiError(response, error);
        }
        onSaved(data);
        onClose();
      } catch (err) {
        setErrorMessage(
          err instanceof Error ? err.message : "Unable to look up UK postcode right now.",
        );
      } finally {
        setIsSubmitting(false);
      }
      return;
    }

    if (!hasValidManualNumbers) {
      setErrorMessage("Latitude must be -90 to 90 and longitude must be -180 to 180.");
      return;
    }

    setIsSubmitting(true);
    try {
      const { data, error, response } = await apiClient.PUT("/api/lakes/locations/manual", {
        body: { lake: cleanLake, latitude: parsedLat, longitude: parsedLon },
      });
      if (error || !data) {
        throw toApiError(response, error);
      }
      onSaved(data);
      onClose();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to save lake coordinates.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={isEditingExisting ? "Edit Coordinates" : "Add Coordinates"}
      icon="lake-pin"
      badge={
        initialLakeName.trim() ? (
          <span className="px-gutter-sm py-[2px] rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm text-secondary shrink-0">
            {initialLakeName.trim()}
          </span>
        ) : undefined
      }
      testId="add-lake-coords-sheet"
    >
      <p className="font-body text-body-md text-on-surface-variant text-pretty">
        Enter a UK outward postcode (e.g. MK7) or approximate latitude/longitude. Coordinates are
        rounded to ~1.1 km so exact swim pins are never stored.
      </p>

      {offlineLocked && (
        <p
          role="status"
          className="rounded bg-surface-container-lowest border border-offline px-gutter-md py-gutter-sm font-body text-label-sm text-offline"
        >
          Offline — reconnect to update lake coordinates or look up UK postcodes.
        </p>
      )}

      {errorMessage && (
        <p
          role="alert"
          className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
        >
          {errorMessage}
        </p>
      )}

      {/* Segmented Mode Toggle */}
      <div
        role="tablist"
        aria-label="Coordinate entry mode"
        className="grid grid-cols-2 gap-gutter-xs rounded-sm bg-surface-container border border-outline-variant p-gutter-xs"
      >
        <button
          type="button"
          role="tab"
          aria-selected={mode === "postcode"}
          onClick={() => {
            setMode("postcode");
            setErrorMessage(null);
          }}
          className={`min-h-touch-min rounded-sm font-label text-label-md transition-colors duration-100 active:scale-[0.98] ${
            mode === "postcode"
              ? "bg-primary text-on-primary"
              : "text-on-surface-variant"
          }`}
        >
          UK Postcode
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "manual"}
          onClick={() => {
            setMode("manual");
            setErrorMessage(null);
          }}
          className={`min-h-touch-min rounded-sm font-label text-label-md transition-colors duration-100 active:scale-[0.98] ${
            mode === "manual"
              ? "bg-primary text-on-primary"
              : "text-on-surface-variant"
          }`}
        >
          Lat / Lon
        </button>
      </div>

      <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-gutter-md">
        <label className="flex flex-col gap-gutter-xs">
          <span className="font-label text-label-md text-on-surface-variant">Lake Name</span>
          <input
            type="text"
            value={lakeName}
            readOnly={lockLakeName}
            disabled={lockLakeName}
            onChange={(e) => setLakeName(e.target.value)}
            placeholder="e.g. Dovecote"
            className="w-full min-h-touch-min bg-surface-container border border-outline-variant rounded px-gutter-md font-body text-body-md text-on-surface placeholder:text-on-surface-variant/60 focus:border-primary disabled:opacity-70"
          />
        </label>

        {mode === "postcode" ? (
          <div role="tabpanel" aria-label="UK Postcode entry" className="flex flex-col gap-gutter-xs">
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-on-surface-variant">
                UK Outward or Full Postcode
              </span>
              <input
                type="text"
                value={postcode}
                autoCapitalize="characters"
                onChange={(e) => setPostcode(e.target.value)}
                placeholder="e.g. MK7"
                className="w-full min-h-touch-min bg-surface-container border border-outline-variant rounded px-gutter-md font-body text-body-md text-on-surface uppercase placeholder:normal-case placeholder:text-on-surface-variant/60 focus:border-primary"
              />
            </label>
          </div>
        ) : (
          <div
            role="tabpanel"
            aria-label="Manual latitude and longitude entry"
            className="grid grid-cols-2 gap-gutter-sm"
          >
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-on-surface-variant">Latitude</span>
              <input
                type="text"
                inputMode="decimal"
                value={latitudeText}
                onChange={(e) => setLatitudeText(e.target.value)}
                placeholder="52.04"
                className="w-full min-h-touch-min bg-surface-container border border-outline-variant rounded px-gutter-md font-body text-body-md text-on-surface tabular-nums placeholder:text-on-surface-variant/60 focus:border-primary"
              />
            </label>
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-on-surface-variant">Longitude</span>
              <input
                type="text"
                inputMode="decimal"
                value={longitudeText}
                onChange={(e) => setLongitudeText(e.target.value)}
                placeholder="-0.76"
                className="w-full min-h-touch-min bg-surface-container border border-outline-variant rounded px-gutter-md font-body text-body-md text-on-surface tabular-nums placeholder:text-on-surface-variant/60 focus:border-primary"
              />
            </label>
          </div>
        )}

        {/* Approx Rounded Grid Preview */}
        <div className="bg-surface-container border border-outline-variant rounded-sm px-gutter-md py-gutter-sm flex items-center justify-between gap-gutter-sm">
          <span className="font-label text-label-sm text-on-surface-variant uppercase shrink-0">
            Approx. Grid
          </span>
          <span
            data-testid="coords-preview"
            className="font-mono text-mono-md text-secondary tabular-nums text-right"
          >
            {previewText}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-gutter-sm pt-gutter-xs">
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onClose}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container text-on-surface border border-outline-variant font-label text-label-md active:scale-[0.98] disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isSubmitting || offlineLocked}
            className="min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md active:scale-[0.98] disabled:opacity-50"
          >
            {isSubmitting ? "Saving..." : "Save & Fetch"}
          </button>
        </div>
      </form>
    </BottomSheet>
  );
}
