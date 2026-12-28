import { beforeEach, describe, expect, it } from "vitest";
import type { OfflineSyncResponseDTO } from "../../api/client";
import {
  CACHED_ANALYTICS_STORAGE_KEY,
  CACHED_CONDITIONS_LAKES_STORAGE_KEY,
  CACHED_SESSIONS_STORAGE_KEY,
  OFFLINE_CONTEXT_STORAGE_KEY,
  OFFLINE_QUEUE_STORAGE_KEY,
  buildColdBootOfflineBootstrap,
  clearOfflineContextCache,
  createCatchEvent,
  createEndSessionEvent,
  createStartSessionEvent,
  createSwitchSwimEvent,
  deriveEffectiveOfflineSession,
  deriveQueuedCatchesForActiveSession,
  formatSyncToastMessage,
  loadCachedAnalyticsSnapshot,
  loadCachedConditionsLakes,
  loadCachedSessions,
  loadOfflineContext,
  loadOfflineQueue,
  removeClearableEvents,
  saveCachedAnalyticsSnapshot,
  saveCachedConditionsLakes,
  saveCachedSessions,
  saveOfflineContext,
  saveOfflineQueue,
  sortOfflineEventsChronologically,
} from "../queueStore";

describe("queueStore", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("persists and reloads offline queue events using exact backend localStorage keys", () => {
    const startEv = createStartSessionEvent({
      lakeName: "Dovecote",
      swimName: "Motorway Swim",
      startTime: "2026-12-27T06:00",
    });
    const catchEv = createCatchEvent({
      lakeName: "Dovecote",
      swimName: "Motorway Swim",
      carpType: "Mirror",
      rod: "Middle",
      weightGrams: 11113,
      caughtAt: "2026-12-27T08:15",
      bait: "Cell Boilie",
      rig: "Ronnie Rig",
    });

    saveOfflineQueue([startEv, catchEv]);
    expect(window.localStorage.getItem(OFFLINE_QUEUE_STORAGE_KEY)).toContain("Motorway Swim");

    const loaded = loadOfflineQueue();
    expect(loaded).toHaveLength(2);
    expect(loaded[0]?.type).toBe("start_session");
    expect(loaded[1]?.type).toBe("catch");
  });

  it("derives optimistic active session, swim switches, end session, and active queued catches chronologically", () => {
    const startEv = createStartSessionEvent({
      lakeName: "Dovecote",
      swimName: "Motorway Swim",
      startTime: "2026-12-27T06:00",
    });
    const catch1 = createCatchEvent({
      lakeName: "Dovecote",
      swimName: "Motorway Swim",
      carpType: "Mirror",
      rod: "Left",
      weightGrams: 10000,
      caughtAt: "2026-12-27T07:00",
    });
    const switchEv = createSwitchSwimEvent({
      lakeName: "Dovecote",
      swimName: "Point Swim",
      switchedAt: "2026-12-27T09:00",
    });
    const catch2 = createCatchEvent({
      lakeName: "Dovecote",
      swimName: "Point Swim",
      carpType: "Common",
      rod: "Right",
      weightGrams: 12000,
      caughtAt: "2026-12-27T11:30",
    });

    // Pass out of order to verify chronological folding
    const effective = deriveEffectiveOfflineSession(null, [catch2, switchEv, startEv, catch1]);
    expect(effective).toEqual({
      session_id: null,
      lake_name: "Dovecote",
      swim_name: "Point Swim",
      start_time: "2026-12-27T06:00",
      is_offline_only: true,
    });

    const activeQueuedCatches = deriveQueuedCatchesForActiveSession(
      [catch1, switchEv, startEv, catch2],
      "Dovecote",
    );
    expect(activeQueuedCatches.map((c) => c.weight_grams)).toEqual([12000, 10000]);

    // Ending the session clears derived active session
    const endEv = createEndSessionEvent({
      lakeName: "Dovecote",
      endTime: "2026-12-27T16:00",
    });
    expect(deriveEffectiveOfflineSession(null, [startEv, switchEv, endEv])).toBeNull();
  });

  it("removes only clearable_event_ids while retaining failed items for retry", () => {
    const ev1 = createStartSessionEvent({
      lakeName: "Dovecote",
      swimName: "Point",
      startTime: "2026-12-27T06:00",
    });
    const ev2 = createCatchEvent({
      lakeName: "Dovecote",
      swimName: "Point",
      carpType: "Mirror",
      rod: "Middle",
      weightGrams: 11113,
      caughtAt: "2026-12-27T08:00",
    });

    const remaining = removeClearableEvents([ev1, ev2], [ev1.event_id]);
    expect(remaining).toHaveLength(1);
    expect(remaining[0]?.event_id).toBe(ev2.event_id);
  });

  it("sorts equal timestamps by backend priority (start -> switch -> catch -> end)", () => {
    const ts = "2026-12-27T10:00";
    const endEv = createEndSessionEvent({ endTime: ts });
    const catchEv = createCatchEvent({
      carpType: "Mirror",
      rod: "Left",
      weightGrams: 9000,
      caughtAt: ts,
    });
    const switchEv = createSwitchSwimEvent({ swimName: "Snags", switchedAt: ts });
    const startEv = createStartSessionEvent({
      lakeName: "Pit 2",
      swimName: "Point",
      startTime: ts,
    });

    const sorted = sortOfflineEventsChronologically([endEv, catchEv, switchEv, startEv]);
    expect(sorted.map((e) => e.type)).toEqual([
      "start_session",
      "switch_swim",
      "catch",
      "end_session",
    ]);
  });

  it("builds cold-boot offline bootstrap from cached context and clears cache cleanly on lock", () => {
    saveOfflineContext({
      active_session: {
        session_id: 9,
        lake_name: "Pit 2",
        swim_name: "Reeds",
        start_time: "2026-12-27T05:30",
      },
      known_lakes: ["Pit 2", "Dovecote"],
      known_swims_by_lake: { "Pit 2": ["Reeds", "Point"] },
      all_swims: ["Reeds", "Point"],
      known_baits: ["Cell Boilie"],
      known_rigs: ["Ronnie Rig"],
      primary_unit: "lb",
      updated_at: "2026-12-27T05:35:00Z",
    });

    const loaded = loadOfflineContext();
    expect(loaded?.active_session?.lake_name).toBe("Pit 2");
    expect(window.localStorage.getItem(OFFLINE_CONTEXT_STORAGE_KEY)).toBeTruthy();

    const offlineBoot = buildColdBootOfflineBootstrap(loaded!, {
      is_test_mode: true,
      environment_label: "Test",
      saved_at: "2026-12-27T05:35:00Z",
    });
    expect(offlineBoot.is_test_mode).toBe(true);
    expect(offlineBoot.environment_label).toBe("Test");
    expect(offlineBoot.active_session?.lake_name).toBe("Pit 2");
    expect(offlineBoot.tackle.baits).toEqual(["Cell Boilie"]);

    clearOfflineContextCache();
    expect(loadOfflineContext()).toBeNull();
  });

  it("formats reconnect sync toast in active lb/oz or kg units", () => {
    const report: OfflineSyncResponseDTO = {
      total_received: 1,
      synced: [
        {
          event_id: "off_1",
          event_type: "catch",
          label: "Mirror (11113g, Middle rod)",
          timestamp: "2026-12-27T08:00",
          weather_enriched: true,
          carp_type: "Mirror",
          weight_grams: 11113,
          rod: "Middle",
        },
      ],
      duplicates: [],
      failed: [],
      clearable_event_ids: ["off_1"],
      synced_count: 1,
      duplicate_count: 0,
      failed_count: 0,
      has_activity: true,
    };

    expect(formatSyncToastMessage(report, "lb")).toBe("Synced 24 lb 8 oz Mirror catch");
    expect(formatSyncToastMessage(report, "kg")).toBe("Synced 11.11 kg Mirror catch");
  });

  it("caches read-only sessions and conditions lake coordinates and wipes both on lock", () => {
    saveCachedSessions({
      items: [
        {
          id: 1,
          lake_name: "Dovecote",
          start_time: "2026-12-14T18:30",
          end_time: "2026-12-16T13:42",
          notes: "Winter session",
          total_catches: 4,
          mirror_count: 3,
          common_count: 1,
          pb_weight_grams: 17463,
          photo_count: 2,
          swims_fished: 3,
        },
      ],
      total: 1,
      lakeFilter: null,
      savedAt: "2026-12-28T10:00:00Z",
    });
    saveCachedConditionsLakes([
      { lake: "Dovecote", configured: true, latitude: 52.04, longitude: -0.76 },
      { lake: "Pit 2", configured: false, latitude: null, longitude: null },
    ]);

    expect(window.localStorage.getItem(CACHED_SESSIONS_STORAGE_KEY)).toContain("Dovecote");
    expect(window.localStorage.getItem(CACHED_CONDITIONS_LAKES_STORAGE_KEY)).toContain("52.04");
    expect(loadCachedSessions()?.items[0]?.lake_name).toBe("Dovecote");
    expect(loadCachedConditionsLakes()).toHaveLength(2);

    clearOfflineContextCache();
    expect(loadCachedSessions()).toBeNull();
    expect(loadCachedConditionsLakes()).toBeNull();
  });

  it("caches read-only analytics snapshots and wipes them on lock", () => {
    saveCachedAnalyticsSnapshot({
      lakeScope: "Dovecote",
      savedAt: "2026-12-28T13:00:00Z",
      snapshot: {
        lake_scope: "Dovecote",
        summary: {
          total_catches: 5,
          mirror_count: 3,
          common_count: 2,
          personal_best_grams: 17463,
          average_weight_grams: 12000,
          total_sessions: 3,
          closed_sessions: 2,
          open_sessions_excluded: 1,
          blank_sessions: 0,
          blank_rate_pct: 0,
          total_hours_fished: 48,
          closed_session_catches: 4,
          hours_per_fish: 12,
        },
        pb_progression: [],
        hourly_bites_uk: [],
        weight_grams_list: [17463, 12000],
        swim_efficiency: [],
        rod_breakdown: [],
        bait_leaderboard: [],
        rig_leaderboard: [],
        bait_rig_matrix: [],
        pressure_trend_breakdown: [],
        wind_direction_breakdown: [],
        moon_phase_breakdown: [],
      },
    });

    expect(window.localStorage.getItem(CACHED_ANALYTICS_STORAGE_KEY)).toContain("17463");
    expect(loadCachedAnalyticsSnapshot()?.lakeScope).toBe("Dovecote");
    expect(loadCachedAnalyticsSnapshot()?.snapshot.summary.personal_best_grams).toBe(17463);

    clearOfflineContextCache();
    expect(loadCachedAnalyticsSnapshot()).toBeNull();
  });
});
