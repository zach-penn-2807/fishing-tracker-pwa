import { useEffect, useId, useRef, useState } from "react";
import type { CarpType, CatchDTO, RodPosition } from "../api/client";
import { useApp } from "../context/AppContext";
import { formatClockTime, formatShortDateTime } from "../utils/datetime";
import { formatWeight } from "../utils/formatting";
import { PixelIcon } from "./icons/PixelIcons";

export interface LightboxPhotoItem {
  readonly id: number;
  readonly photo_key: string;
  readonly weight_grams: number;
  readonly carp_type: CarpType;
  readonly rod: RodPosition;
  readonly caught_at: string;
  readonly lake_name: string;
  readonly swim_name: string;
  readonly bait?: string | null;
  readonly rig?: string | null;
  readonly air_pressure_hpa?: number | null;
  readonly pressure_trend?: string | null;
  readonly wind_direction?: string | null;
  readonly wind_speed_mph?: number | null;
  readonly temperature_c?: number | null;
  readonly moon_illumination_pct: number;
  readonly moon_phase: string;
  readonly description?: string;
  readonly notes?: string;
}

/** Convert a CatchDTO with a non-null photo_key into a LightboxPhotoItem. */
export function catchToLightboxItem(catchRecord: CatchDTO): LightboxPhotoItem | null {
  if (!catchRecord.photo_key) {
    return null;
  }
  return {
    id: catchRecord.id,
    photo_key: catchRecord.photo_key,
    weight_grams: catchRecord.weight_grams,
    carp_type: catchRecord.carp_type,
    rod: catchRecord.rod,
    caught_at: catchRecord.caught_at,
    lake_name: catchRecord.lake_name,
    swim_name: catchRecord.swim_name,
    bait: catchRecord.bait,
    rig: catchRecord.rig,
    air_pressure_hpa: catchRecord.air_pressure_hpa,
    pressure_trend: catchRecord.pressure_trend,
    wind_direction: catchRecord.wind_direction,
    wind_speed_mph: catchRecord.wind_speed_mph,
    temperature_c: catchRecord.temperature_c,
    moon_illumination_pct: catchRecord.moon_illumination_pct,
    moon_phase: catchRecord.moon_phase,
    description: catchRecord.description,
    notes: catchRecord.notes,
  };
}

export interface PhotoLightboxProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly photos: readonly LightboxPhotoItem[];
  readonly initialIndex?: number;
  /** True all-time PB in grams. Gold PB trophy badge only lights up on an exact match. */
  readonly allTimePbGrams?: number | null;
}

function formatDateOnly(iso: string): string {
  const full = formatShortDateTime(iso, " • ");
  const datePart = full.split(" • ")[0] ?? full;
  const yearMatch = /^(\d{4})-/.exec(iso.trim());
  return yearMatch?.[1] ? `${datePart} ${yearMatch[1]}` : datePart;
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

/**
 * Full-bleed Emerald Sonar catch photo viewer built on native modal <dialog>.
 * Reusable across Phase 16 Sessions detail view and Phase 18 Explore PB Photo Gallery.
 */
export function PhotoLightbox({
  open,
  onClose,
  photos,
  initialIndex = 0,
  allTimePbGrams = null,
}: PhotoLightboxProps) {
  const { weightUnit, setWeightUnit } = useApp();
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const [activeIndex, setActiveIndex] = useState(0);
  const [failedPhotoKeys, setFailedPhotoKeys] = useState<Readonly<Record<string, boolean>>>({});

  useEffect(() => {
    if (!open) {
      return;
    }
    const clamped = Math.max(0, Math.min(initialIndex, Math.max(0, photos.length - 1)));
    setActiveIndex(clamped);
    setFailedPhotoKeys({});
  }, [open, initialIndex, photos.length]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && photos.length > 0) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") {
          try {
            dialog.showModal();
          } catch {
            dialog.setAttribute("open", "");
          }
        } else {
          dialog.setAttribute("open", "");
        }
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") {
        dialog.close();
      } else {
        dialog.removeAttribute("open");
      }
    }
  }, [open, photos.length]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !open || photos.length === 0) {
      return;
    }

    const handleClose = () => {
      dialog.returnValue = "";
      onCloseRef.current();
    };

    const handleCancel = (event: Event) => {
      event.preventDefault();
      onCloseRef.current();
    };

    const supportsShowModal = typeof dialog.showModal === "function";
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!supportsShowModal && event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (photos.length > 1) {
        if (event.key === "ArrowLeft") {
          event.preventDefault();
          setActiveIndex((prev) => (prev - 1 + photos.length) % photos.length);
        } else if (event.key === "ArrowRight") {
          event.preventDefault();
          setActiveIndex((prev) => (prev + 1) % photos.length);
        }
      }
    };

    dialog.addEventListener("close", handleClose);
    dialog.addEventListener("cancel", handleCancel);
    window.addEventListener("keydown", handleKeyDown);

    return () => {
      dialog.removeEventListener("close", handleClose);
      dialog.removeEventListener("cancel", handleCancel);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, photos.length]);

  if (!open || photos.length === 0) {
    return null;
  }

  const safeIndex = Math.max(0, Math.min(activeIndex, photos.length - 1));
  const current = photos[safeIndex]!;
  const isAllTimePb = allTimePbGrams != null && current.weight_grams === allTimePbGrams;
  const weightText = formatWeight(current.weight_grams, weightUnit, false);
  const photoUrl = `/api/photos/${current.photo_key}`;
  const imageFailed = Boolean(failedPhotoKeys[current.photo_key]);

  const pressureParts: string[] = [];
  if (current.air_pressure_hpa != null && Number.isFinite(current.air_pressure_hpa)) {
    pressureParts.push(`${Math.round(current.air_pressure_hpa)} hPa`);
  }
  if (current.pressure_trend?.trim()) {
    pressureParts.push(current.pressure_trend.trim());
  }
  const pressureLabel = pressureParts.join(" ");

  const windTempParts: string[] = [];
  if (current.wind_speed_mph != null && Number.isFinite(current.wind_speed_mph)) {
    const dir = current.wind_direction?.trim() ? `${current.wind_direction.trim()} ` : "";
    windTempParts.push(`${dir}${Math.round(current.wind_speed_mph)} mph`);
  }
  if (current.temperature_c != null && Number.isFinite(current.temperature_c)) {
    windTempParts.push(`${Math.round(current.temperature_c)}°C`);
  }
  const windTempLabel = windTempParts.join(" • ");

  const noteLine = [current.description?.trim(), current.notes?.trim()]
    .filter(Boolean)
    .join(" — ");

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      data-testid="photo-lightbox"
      className="carp-lightbox pt-safe-top pb-safe-bottom"
      {...({ closedby: "any" } as Record<string, string>)}
    >
      {/* Top Bar: Counter + Inline Unit Toggle + Close */}
      <header className="w-full px-page-margin py-gutter-sm flex items-center justify-between gap-gutter-sm border-b border-outline-variant bg-surface-container-lowest sonar-grid-bg">
        <div className="flex items-center gap-gutter-sm">
          <h1 id={titleId} className="visually-hidden">
            Catch photo viewer
          </h1>
          <span
            data-testid="lightbox-counter"
            className="px-gutter-sm py-gutter-xs rounded-sm bg-surface-container border border-outline-variant font-mono text-mono-md text-secondary tabular-nums"
          >
            {safeIndex + 1} / {photos.length}
          </span>

          <div
            role="group"
            aria-label="Lightbox weight unit"
            className="inline-flex items-center rounded-sm bg-surface-container border border-outline-variant p-[3px] gap-[2px]"
          >
            <button
              type="button"
              aria-pressed={weightUnit === "lb"}
              onClick={() => setWeightUnit("lb")}
              className={`min-h-[34px] px-gutter-sm rounded-[6px] font-label text-label-sm transition-colors duration-100 active:scale-[0.98] ${
                weightUnit === "lb" ? "bg-primary text-on-primary" : "text-on-surface-variant"
              }`}
            >
              lb/oz
            </button>
            <button
              type="button"
              aria-pressed={weightUnit === "kg"}
              onClick={() => setWeightUnit("kg")}
              className={`min-h-[34px] px-gutter-sm rounded-[6px] font-label text-label-sm transition-colors duration-100 active:scale-[0.98] ${
                weightUnit === "kg" ? "bg-primary text-on-primary" : "text-on-surface-variant"
              }`}
            >
              kg
            </button>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label="Close photo lightbox"
          className="min-w-touch-min min-h-touch-min rounded-sm bg-surface-container border border-outline text-on-surface flex items-center justify-center shrink-0 transition-transform duration-100 active:scale-[0.98]"
        >
          <PixelIcon name="ui-close" size={18} />
        </button>
      </header>

      {/* Main Photo Stage */}
      <div className="flex-1 flex flex-col justify-center px-gutter-sm py-gutter-md gap-gutter-md">
        <div className="relative w-full bg-surface-container-lowest border border-outline-variant rounded overflow-hidden min-h-[280px] flex items-center justify-center">
          {imageFailed ? (
            <div className="px-gutter-lg py-gutter-xl flex flex-col items-center gap-gutter-sm text-center">
              <PixelIcon name="media-camera" size={28} />
              <p className="font-body text-body-md text-on-surface-variant">
                Photo unavailable right now (reconnect to load private image).
              </p>
            </div>
          ) : (
            <img
              src={photoUrl}
              alt={`${weightText} ${current.carp_type} carp at ${current.lake_name}`}
              onError={() =>
                setFailedPhotoKeys((prev) => ({ ...prev, [current.photo_key]: true }))
              }
              className="w-full max-h-[380px] object-contain bg-surface-container-lowest block"
            />
          )}

          {photos.length > 1 && (
            <div className="absolute inset-x-gutter-sm top-1/2 -translate-y-1/2 flex items-center justify-between pointer-events-none">
              <button
                type="button"
                aria-label="Previous catch photo"
                onClick={() =>
                  setActiveIndex((prev) => (prev - 1 + photos.length) % photos.length)
                }
                className="pointer-events-auto min-w-touch-min min-h-touch-min rounded-sm bg-surface-container-lowest/90 border border-outline text-on-surface flex items-center justify-center transition-transform duration-100 active:scale-[0.98]"
              >
                <PixelIcon name="ui-chevron-right" size={18} className="rotate-180" />
              </button>

              <button
                type="button"
                aria-label="Next catch photo"
                onClick={() => setActiveIndex((prev) => (prev + 1) % photos.length)}
                className="pointer-events-auto min-w-touch-min min-h-touch-min rounded-sm bg-surface-container-lowest/90 border border-outline text-on-surface flex items-center justify-center transition-transform duration-100 active:scale-[0.98]"
              >
                <PixelIcon name="ui-chevron-right" size={18} />
              </button>
            </div>
          )}
        </div>

        {/* Thumbnail Strip */}
        {photos.length > 1 && (
          <div
            role="group"
            aria-label="Catch photo thumbnails"
            className="flex items-center justify-center gap-gutter-sm overflow-x-auto py-gutter-xs"
          >
            {photos.map((item, idx) => {
              const isActive = idx === safeIndex;
              return (
                <button
                  key={`${item.id}-${item.photo_key}`}
                  type="button"
                  aria-label={`View photo ${idx + 1}: ${item.carp_type}`}
                  aria-pressed={isActive}
                  onClick={() => setActiveIndex(idx)}
                  className={`min-w-touch-min min-h-touch-min rounded-sm overflow-hidden border bg-surface-container shrink-0 transition-transform duration-100 active:scale-[0.98] ${
                    isActive ? "border-primary ring-1 ring-primary" : "border-outline-variant opacity-75"
                  }`}
                >
                  <img
                    src={`/api/photos/${item.photo_key}`}
                    alt=""
                    className="w-[56px] h-[48px] object-cover block"
                  />
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Bottom Telemetry Caption Drawer */}
      <footer
        className={`w-full px-page-margin py-gutter-md bg-surface-container border-t ${
          isAllTimePb ? "border-warning" : "border-outline-variant"
        } flex flex-col gap-gutter-sm`}
      >
        <div className="flex items-center gap-gutter-sm min-w-0">
          <span className="bg-surface-container-lowest rounded-sm px-gutter-xs py-gutter-xs border border-outline-variant shrink-0 flex items-center justify-center">
            <PixelIcon
              name={current.carp_type === "Mirror" ? "carp-mirror" : "carp-common"}
              size={18}
            />
          </span>
          <div className="flex flex-col min-w-0">
            <span
              data-testid="lightbox-weight"
              className="font-display text-display-lg text-on-surface tabular-nums leading-none whitespace-nowrap"
            >
              {weightText}
            </span>
            <div className="flex items-center gap-gutter-sm flex-wrap">
              <span className="font-body text-body-md text-on-surface-variant">
                {current.carp_type} • {current.rod} Rod •{" "}
                <span className="font-mono text-mono-md text-secondary tabular-nums">
                  {formatClockTime(current.caught_at)}
                </span>
              </span>
              {isAllTimePb && (
                <span
                  data-testid="lightbox-pb-badge"
                  className="inline-flex items-center gap-gutter-xs px-gutter-sm py-[2px] rounded-sm bg-warning text-on-warning font-label text-label-sm"
                >
                  <PixelIcon name="badge-pb" size={14} />
                  <span>PB</span>
                </span>
              )}
            </div>
          </div>
        </div>

        <p className="font-mono text-mono-md text-secondary tabular-nums">
          {current.lake_name} • {current.swim_name} • {formatDateOnly(current.caught_at)}
        </p>

        <div className="flex flex-wrap gap-gutter-xs">
          {current.bait?.trim() && (
            <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-on-surface">
              <PixelIcon name="tackle-bait" size={12} />
              <span>{current.bait}</span>
            </span>
          )}
          {current.rig?.trim() && (
            <span className="inline-flex items-center gap-gutter-xs px-gutter-sm py-gutter-xs rounded-sm bg-surface-container-low border border-outline-variant font-label text-label-sm text-on-surface">
              <PixelIcon name="tackle-rig" size={12} />
              <span>{current.rig}</span>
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
            <span>{formatCompactMoon(current.moon_phase, current.moon_illumination_pct)}</span>
          </span>
        </div>

        {noteLine && (
          <p className="font-body text-body-md text-on-surface-variant text-pretty">
            {noteLine}
          </p>
        )}
      </footer>
    </dialog>
  );
}
