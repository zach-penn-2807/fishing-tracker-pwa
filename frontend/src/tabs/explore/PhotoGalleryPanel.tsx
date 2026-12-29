import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiClient, toApiError, type CarpType, type CatchDTO } from "../../api/client";
import {
  catchToLightboxItem,
  type LightboxPhotoItem,
} from "../../components/PhotoLightbox";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { useApp } from "../../context/AppContext";
import { formatShortDateTime } from "../../utils/datetime";
import { formatWeight } from "../../utils/formatting";

export const GALLERY_PAGE_SIZE = 12;

export interface PhotoGalleryPanelProps {
  readonly allTimePbGrams: number | null;
  readonly onOpenPhoto: (items: LightboxPhotoItem[], initialIndex: number) => void;
  readonly onSwitchToStats: () => void;
}

function formatCompactDate(iso: string): string {
  const short = formatShortDateTime(iso, " • ").split(" • ")[0] ?? iso;
  const yearMatch = /^(\d{2})(\d{2})-/.exec(iso.trim());
  return yearMatch?.[2] ? `${short} ${yearMatch[2]}` : short;
}

export function PhotoGalleryPanel({
  allTimePbGrams,
  onOpenPhoto,
  onSwitchToStats,
}: PhotoGalleryPanelProps) {
  const {
    bootstrap,
    isOnline,
    isColdOfflineBoot,
    weightUnit,
    setActiveTab,
    sessionDataVersion,
  } = useApp();
  const isOfflineMode = !isOnline || isColdOfflineBoot;

  const [speciesFilter, setSpeciesFilter] = useState<CarpType | null>(null);
  const [lakeFilter, setLakeFilter] = useState<string | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(1);

  const [items, setItems] = useState<CatchDTO[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [failedPhotoKeys, setFailedPhotoKeys] = useState<
    Readonly<Record<string, boolean>>
  >({});

  const reqIdRef = useRef(0);

  const knownLakes = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    for (const raw of bootstrap?.tackle.lakes ?? []) {
      const cleaned = raw.trim();
      const key = cleaned.toLowerCase();
      if (cleaned && !seen.has(key)) {
        seen.add(key);
        list.push(cleaned);
      }
    }
    return list;
  }, [bootstrap?.tackle.lakes]);

  const offset = (currentPage - 1) * GALLERY_PAGE_SIZE;
  const totalPages = Math.max(1, Math.ceil(total / GALLERY_PAGE_SIZE));
  const hasActiveFilters = speciesFilter !== null || lakeFilter !== null;

  const fetchGallery = useCallback(async () => {
    if (isOfflineMode) {
      setIsLoading(false);
      return;
    }
    const reqId = ++reqIdRef.current;
    setIsLoading(true);
    setErrorMsg(null);
    setFailedPhotoKeys({});

    try {
      const { data, error, response } = await apiClient.GET("/api/catches", {
        params: {
          query: {
            has_photo: true,
            sort_by: "weight_desc",
            limit: GALLERY_PAGE_SIZE,
            offset,
            carp_type: speciesFilter ? [speciesFilter] : undefined,
            lake_name: lakeFilter ? [lakeFilter] : undefined,
          },
        },
      });
      if (reqId !== reqIdRef.current) return;
      if (error || !data) {
        throw toApiError(response, error);
      }
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setErrorMsg(err instanceof Error ? err.message : "Unable to load photo gallery.");
    } finally {
      if (reqId === reqIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [isOfflineMode, lakeFilter, offset, speciesFilter]);

  useEffect(() => {
    void fetchGallery();
  }, [fetchGallery, sessionDataVersion]);

  const lightboxItems = useMemo(() => {
    const list: LightboxPhotoItem[] = [];
    for (const c of items) {
      const mapped = catchToLightboxItem(c);
      if (mapped) list.push(mapped);
    }
    return list;
  }, [items]);

  const handleOpenCard = (catchId: number) => {
    const idx = lightboxItems.findIndex((item) => item.id === catchId);
    if (idx >= 0) {
      onOpenPhoto(lightboxItems, idx);
    }
  };

  if (isOfflineMode) {
    return (
      <section
        data-testid="gallery-offline-state"
        aria-label="Offline Gallery fallback"
        className="rounded-lg bg-surface-container border border-offline p-gutter-lg flex flex-col gap-gutter-md"
      >
        <div className="flex items-center gap-gutter-sm">
          <PixelIcon name="status-offline" size={20} />
          <h2 className="font-headline text-title-md text-offline">
            Offline — Photo Gallery Paused
          </h2>
        </div>
        <p className="font-body text-body-md text-on-surface-variant">
          Private catch photos are not stored offline to protect your phone storage.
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
    <div data-testid="gallery-panel" className="flex flex-col gap-gutter-md">
      {/* Header + Weight Sort Badge */}
      <div className="flex items-center justify-between gap-gutter-sm">
        <div className="flex items-center gap-gutter-sm">
          <PixelIcon name="badge-pb" size={18} />
          <h2 className="font-headline text-headline-md text-on-surface">
            Photo PB Gallery
          </h2>
        </div>
        <span
          data-testid="gallery-sort-badge"
          className="font-mono text-mono-md text-secondary tabular-nums whitespace-nowrap"
        >
          Weight ↓ ({total})
        </span>
      </div>

      {/* Species Quick Chips */}
      <div
        role="group"
        aria-label="Filter gallery by carp species"
        className="flex items-center gap-gutter-sm overflow-x-auto pb-gutter-xs"
      >
        <button
          type="button"
          aria-pressed={speciesFilter === null}
          onClick={() => {
            setSpeciesFilter(null);
            setCurrentPage(1);
          }}
          className={`min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-sm shrink-0 active:scale-[0.98] ${
            speciesFilter === null
              ? "bg-primary text-on-primary border-primary"
              : "bg-surface-container-low text-on-surface border-outline-variant hover:border-outline"
          }`}
        >
          All
        </button>

        {(["Mirror", "Common"] as const).map((species) => {
          const active = speciesFilter === species;
          return (
            <button
              key={species}
              type="button"
              aria-pressed={active}
              onClick={() => {
                setSpeciesFilter(species);
                setCurrentPage(1);
              }}
              className={`min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-sm inline-flex items-center gap-gutter-xs shrink-0 active:scale-[0.98] ${
                active
                  ? "bg-primary text-on-primary border-primary"
                  : "bg-surface-container-low text-on-surface border-outline-variant hover:border-outline"
              }`}
            >
              <span className="bg-surface-container-lowest rounded-sm px-[3px] py-[2px] border border-outline-variant inline-flex items-center justify-center">
                <PixelIcon
                  name={species === "Mirror" ? "carp-mirror" : "carp-common"}
                  size={14}
                />
              </span>
              <span>{species}</span>
            </button>
          );
        })}
      </div>

      {/* Lake Quick Chips */}
      {knownLakes.length > 0 && (
        <div
          role="group"
          aria-label="Filter gallery by lake"
          className="flex items-center gap-gutter-sm overflow-x-auto pb-gutter-xs"
        >
          <button
            type="button"
            aria-pressed={lakeFilter === null}
            onClick={() => {
              setLakeFilter(null);
              setCurrentPage(1);
            }}
            className={`min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-sm shrink-0 active:scale-[0.98] ${
              lakeFilter === null
                ? "bg-secondary text-on-secondary border-secondary"
                : "bg-surface-container-low text-on-surface border-outline-variant hover:border-outline"
            }`}
          >
            All Lakes
          </button>
          {knownLakes.map((lake) => {
            const active = lakeFilter === lake;
            return (
              <button
                key={lake}
                type="button"
                aria-pressed={active}
                onClick={() => {
                  setLakeFilter(lake);
                  setCurrentPage(1);
                }}
                className={`min-h-touch-min px-gutter-md rounded-sm border font-headline text-label-sm shrink-0 active:scale-[0.98] ${
                  active
                    ? "bg-secondary text-on-secondary border-secondary"
                    : "bg-surface-container-low text-on-surface border-outline-variant hover:border-outline"
                }`}
              >
                {lake}
              </button>
            );
          })}
        </div>
      )}

      {/* 2-Column Loading Skeleton */}
      {isLoading && (
        <div
          data-testid="gallery-loading-skeleton"
          aria-busy="true"
          className="grid grid-cols-2 gap-gutter-sm animate-pulse"
        >
          {Array.from({ length: 4 }, (_, idx) => (
            <div
              key={idx}
              className="aspect-[3/4] rounded bg-surface-container-low border border-outline-variant p-gutter-sm flex flex-col justify-between"
            >
              <div className="flex items-center justify-between gap-gutter-xs">
                <div className="h-6 w-12 rounded-sm bg-surface-container-high" />
                <div className="h-6 w-8 rounded-sm bg-surface-container-high" />
              </div>
              <div className="flex flex-col gap-gutter-xs">
                <div className="h-6 w-24 rounded-sm bg-surface-container-high" />
                <div className="h-4 w-20 rounded-sm bg-surface-container" />
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Error State */}
      {!isLoading && errorMsg && (
        <section
          role="alert"
          className="rounded-lg bg-surface-container border border-danger p-gutter-lg flex flex-col items-center text-center gap-gutter-sm"
        >
          <p className="font-body text-body-md text-danger">{errorMsg}</p>
          <button
            type="button"
            onClick={() => void fetchGallery()}
            className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-surface-container-high border border-outline text-primary font-headline text-label-md"
          >
            Retry
          </button>
        </section>
      )}

      {/* Empty State */}
      {!isLoading && !errorMsg && items.length === 0 && (
        <section
          data-testid="gallery-empty-state"
          className="rounded-lg bg-surface-container-low border border-outline-variant p-gutter-xl flex flex-col items-center text-center gap-gutter-md"
        >
          <div className="w-14 h-14 rounded-sm bg-surface-container border border-outline-variant flex items-center justify-center">
            <PixelIcon name="media-camera" size={28} />
          </div>
          <div className="flex flex-col gap-gutter-xs">
            <h3 className="font-headline text-headline-md text-on-surface">
              {hasActiveFilters ? "No matching catch photos" : "No Catch Photos Yet"}
            </h3>
            <p className="font-body text-body-md text-on-surface-variant">
              {hasActiveFilters
                ? "Try resetting your species or lake filter to view more catch photos."
                : bootstrap?.is_demo_mode
                  ? "Demo sessions start without stock photos. Attach up to 5 test photos to any catch in Sessions (or while logging) to try EXIF/GPS-stripped WebP uploads and build your PB trophy wall."
                  : "Attach bankside photos to your catches in Sessions to build your PB trophy wall."}
            </p>
          </div>
          {hasActiveFilters ? (
            <button
              type="button"
              onClick={() => {
                setSpeciesFilter(null);
                setLakeFilter(null);
                setCurrentPage(1);
              }}
              className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-primary text-on-primary font-headline text-label-md uppercase"
            >
              Reset Gallery Filters
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setActiveTab("sessions")}
              className="w-full min-h-touch-min px-gutter-lg rounded-sm bg-primary text-on-primary font-headline text-label-md uppercase"
            >
              Attach Photos in Sessions
            </button>
          )}
        </section>
      )}

      {/* 2-Column Portrait Photo Grid */}
      {!isLoading && !errorMsg && items.length > 0 && (
        <div
          data-testid="pb-gallery-grid"
          className="grid grid-cols-2 gap-gutter-sm items-stretch"
        >
          {items.map((c, idx) => {
            const rank = offset + idx + 1;
            const photoKey = c.photo_key ?? "";
            const isAllTimePb =
              allTimePbGrams != null &&
              allTimePbGrams > 0 &&
              c.weight_grams === allTimePbGrams;
            const weightLabel = formatWeight(c.weight_grams, weightUnit, false);
            const broken = Boolean(photoKey && failedPhotoKeys[photoKey]);

            return (
              <button
                key={c.id}
                type="button"
                data-testid="pb-photo-card"
                aria-label={`View ${weightLabel} ${c.carp_type} from ${c.lake_name}`}
                onClick={() => handleOpenCard(c.id)}
                className={`group relative aspect-[3/4] w-full rounded bg-surface-container-low border overflow-hidden text-left transition-colors duration-100 hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary active:scale-[0.98] ${
                  isAllTimePb ? "border-warning" : "border-outline-variant"
                }`}
              >
                {broken || !photoKey ? (
                  <div className="w-full h-full flex flex-col items-center justify-center gap-gutter-xs p-gutter-sm bg-surface-container-lowest">
                    <PixelIcon name="media-camera" size={24} />
                    <span className="font-body text-label-sm text-on-surface-variant text-center">
                      Photo unavailable
                    </span>
                  </div>
                ) : (
                  <img
                    src={`/api/photos/${encodeURIComponent(photoKey)}`}
                    alt={`${weightLabel} ${c.carp_type} at ${c.lake_name}`}
                    loading="lazy"
                    decoding="async"
                    onError={() =>
                      setFailedPhotoKeys((prev) => ({ ...prev, [photoKey]: true }))
                    }
                    className="w-full h-full object-cover block"
                  />
                )}

                {/* Top-Left Rank / Strict All-Time PB Trophy Pill */}
                <span
                  data-testid={isAllTimePb ? "gallery-pb-badge" : "gallery-rank-badge"}
                  className={`absolute top-gutter-xs left-gutter-xs px-gutter-sm py-[2px] rounded-sm font-headline text-label-sm inline-flex items-center gap-[3px] border ${
                    isAllTimePb
                      ? "bg-warning text-on-warning border-warning"
                      : "bg-surface-container-lowest/90 text-on-surface border-outline-variant"
                  }`}
                >
                  {isAllTimePb && <PixelIcon name="badge-pb" size={12} />}
                  <span>{isAllTimePb ? `#${rank} PB` : `#${rank}`}</span>
                </span>

                {/* Top-Right Species Sprite Badge */}
                <span className="absolute top-gutter-xs right-gutter-xs px-[4px] py-[3px] rounded-sm bg-surface-container-lowest/90 border border-outline-variant inline-flex items-center justify-center">
                  <PixelIcon
                    name={c.carp_type === "Mirror" ? "carp-mirror" : "carp-common"}
                    size={14}
                  />
                </span>

                {/* Bottom Gradient Scrim */}
                <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-surface-container-lowest via-surface-container-lowest/90 to-transparent pt-6 pb-gutter-sm px-gutter-sm flex flex-col gap-[2px]">
                  <span className="font-mono text-mono-lg text-primary tabular-nums leading-none whitespace-nowrap">
                    {weightLabel}
                  </span>
                  <div className="flex items-center justify-between gap-gutter-xs">
                    <span className="font-label text-label-sm text-on-surface truncate">
                      {c.lake_name}
                    </span>
                    <span className="font-mono text-[13px] text-on-surface-variant tabular-nums shrink-0">
                      {formatCompactDate(c.caught_at)}
                    </span>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Hardware Pagination Bar */}
      {!isLoading && !errorMsg && total > GALLERY_PAGE_SIZE && (
        <nav
          aria-label="Photo gallery pagination"
          className="grid grid-cols-[1fr_auto_1fr] items-center gap-gutter-sm pt-gutter-xs"
        >
          <button
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setCurrentPage((prev) => Math.max(1, prev - 1))}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface font-headline text-label-md disabled:opacity-40"
          >
            Prev
          </button>
          <span className="font-mono text-mono-md text-secondary tabular-nums px-gutter-sm">
            {currentPage} / {totalPages}
          </span>
          <button
            type="button"
            disabled={currentPage >= totalPages}
            onClick={() => setCurrentPage((prev) => Math.min(totalPages, prev + 1))}
            className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface font-headline text-label-md disabled:opacity-40"
          >
            Next
          </button>
        </nav>
      )}
    </div>
  );
}
