import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { PhotoLightbox, type LightboxPhotoItem } from "../components/PhotoLightbox";
import { PixelIcon, type PixelIconName } from "../components/icons/PixelIcons";
import { useApp } from "../context/AppContext";
import { AskPanel } from "./explore/AskPanel";
import { ComparePanel } from "./explore/ComparePanel";
import { FilterPanel } from "./explore/FilterPanel";
import { PhotoGalleryPanel } from "./explore/PhotoGalleryPanel";
import { StatsPanel } from "./explore/StatsPanel";

export type ExploreSubTabId = "ask" | "stats" | "compare" | "filter" | "gallery";

interface ExploreSubTabMeta {
  readonly id: ExploreSubTabId;
  readonly label: string;
  readonly icon: PixelIconName;
}

const EXPLORE_SUB_TABS: readonly ExploreSubTabMeta[] = [
  { id: "ask", label: "Ask", icon: "ui-ai-sparkle" },
  { id: "stats", label: "Stats", icon: "nav-explore" },
  { id: "compare", label: "Compare", icon: "ui-compare" },
  { id: "filter", label: "Filter", icon: "ui-filter" },
  { id: "gallery", label: "Gallery", icon: "media-camera" },
] as const;

export function ExploreTab() {
  const { bootstrap, isOnline, isColdOfflineBoot, sessionDataVersion, trackDemoEvent } = useApp();
  const isOfflineMode = !isOnline || isColdOfflineBoot;

  const [subTab, setSubTab] = useState<ExploreSubTabId>("ask");

  useEffect(() => {
    if (!bootstrap?.is_demo_mode || bootstrap.is_locked) {
      return;
    }
    trackDemoEvent("subtab_view", `explore:${subTab}`);
  }, [bootstrap?.is_demo_mode, bootstrap?.is_locked, subTab, trackDemoEvent]);
  const [carriedFilterPills, setCarriedFilterPills] = useState<readonly string[]>([]);
  const [allTimePbGrams, setAllTimePbGrams] = useState<number | null>(null);
  const [lightboxState, setLightboxState] = useState<{
    readonly open: boolean;
    readonly items: readonly LightboxPhotoItem[];
    readonly initialIndex: number;
  }>({ open: false, items: [], initialIndex: 0 });

  // Non-blocking lookup of true all-time PB so Ask matched catches gate gold PB badge accurately.
  useEffect(() => {
    if (!bootstrap || bootstrap.is_locked || isOfflineMode) {
      return;
    }
    let cancelled = false;
    async function loadPb() {
      try {
        const { data, error } = await apiClient.GET("/api/analytics/snapshot");
        if (cancelled || error || !data) return;
        const pb = data.summary.personal_best_grams;
        setAllTimePbGrams(pb > 0 ? pb : null);
      } catch {
        // Non-blocking: PB trophy badge remains hidden if snapshot request fails.
      }
    }
    void loadPb();
    return () => {
      cancelled = true;
    };
  }, [bootstrap, isOfflineMode, sessionDataVersion]);

  const handleOpenPhoto = useCallback((items: LightboxPhotoItem[], initialIndex: number) => {
    setLightboxState({ open: true, items, initialIndex });
  }, []);

  const handleRefineInFilter = useCallback((pills: readonly string[]) => {
    setCarriedFilterPills(pills);
    setSubTab("filter");
  }, []);

  return (
    <div data-testid="explore-tab" className="flex flex-col gap-gutter-lg">
      {/* 5-Mode Explore Segmented Switcher */}
      <div
        role="tablist"
        aria-label="Explore modes"
        className="grid grid-cols-5 gap-[4px] p-[4px] rounded bg-surface-container-low border border-outline-variant"
      >
        {EXPLORE_SUB_TABS.map((tab) => {
          const isSelected = subTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              data-explore-tab={tab.id}
              aria-selected={isSelected}
              onClick={() => setSubTab(tab.id)}
              className={`min-h-touch-min px-[2px] py-gutter-xs rounded-sm border flex flex-col items-center justify-center gap-[2px] transition-colors duration-100 active:scale-[0.98] ${
                isSelected
                  ? "bg-primary text-on-primary border-primary"
                  : "text-on-surface-variant border-transparent hover:text-on-surface"
              }`}
            >
              <PixelIcon name={tab.icon} size={14} />
              <span className="font-headline text-[11px] leading-tight">{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Active Mode Panel */}
      {subTab === "ask" && (
        <AskPanel
          allTimePbGrams={allTimePbGrams}
          onOpenPhoto={handleOpenPhoto}
          onSwitchToStats={() => setSubTab("stats")}
          onRefineInFilter={handleRefineInFilter}
        />
      )}

      {subTab === "stats" && <StatsPanel onAllTimePbResolved={setAllTimePbGrams} />}

      {subTab === "compare" && (
        <ComparePanel onSwitchToStats={() => setSubTab("stats")} />
      )}

      {subTab === "filter" && (
        <FilterPanel
          allTimePbGrams={allTimePbGrams}
          carriedFilterPills={carriedFilterPills}
          onConsumeCarriedPills={() => setCarriedFilterPills([])}
          onOpenPhoto={handleOpenPhoto}
          onSwitchToStats={() => setSubTab("stats")}
        />
      )}

      {subTab === "gallery" && (
        <PhotoGalleryPanel
          allTimePbGrams={allTimePbGrams}
          onOpenPhoto={handleOpenPhoto}
          onSwitchToStats={() => setSubTab("stats")}
        />
      )}

      {/* Shared Photo Lightbox for Ask Matched Catch Thumbnails */}
      <PhotoLightbox
        open={lightboxState.open}
        onClose={() => setLightboxState((prev) => ({ ...prev, open: false }))}
        photos={lightboxState.items}
        initialIndex={lightboxState.initialIndex}
        allTimePbGrams={allTimePbGrams}
      />
    </div>
  );
}
