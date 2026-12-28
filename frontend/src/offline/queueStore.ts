/**
 * Pure JSON offline queue store, cached bankside context snapshot, optimistic session derivation,
 * and reconnect toast formatting.
 *
 * Uses the exact shared localStorage keys locked in src/utils/offline_sync.py:
 *   - dad_fishing_offline_queue_v1
 *   - dad_fishing_offline_context_v1
 */

import type {
  ActiveSessionSummary,
  AnalyticsSnapshotDTO,
  BootstrapResponse,
  CarpType,
  ConditionsLakeOption,
  OfflineContextSnapshotDTO,
  OfflineSyncResponseDTO,
  RodPosition,
  SessionSummaryDTO,
} from "../api/client";
import { toLocalIsoMinute } from "../utils/datetime";
import { formatWeight, type WeightUnit } from "../utils/formatting";

export const OFFLINE_QUEUE_STORAGE_KEY = "dad_fishing_offline_queue_v1";
export const OFFLINE_CONTEXT_STORAGE_KEY = "dad_fishing_offline_context_v1";
export const OFFLINE_META_STORAGE_KEY = "dad_fishing_offline_meta_v1";
export const CACHED_SESSIONS_STORAGE_KEY = "carp_radar_cached_sessions_v1";
export const CACHED_CONDITIONS_LAKES_STORAGE_KEY = "carp_radar_cached_conditions_lakes_v1";
export const CACHED_ANALYTICS_STORAGE_KEY = "carp_radar_cached_analytics_v1";

export interface CachedAnalyticsPayload {
  readonly snapshot: AnalyticsSnapshotDTO;
  readonly lakeScope: string | null;
  readonly savedAt: string;
}

export interface CachedSessionsPayload {
  readonly items: readonly SessionSummaryDTO[];
  readonly total: number;
  readonly lakeFilter: string | null;
  readonly savedAt: string;
}

export interface OfflineStartSessionEvent {
  readonly event_id: string;
  readonly type: "start_session";
  readonly timestamp: string;
  readonly lake_name: string;
  readonly swim_name: string;
  readonly notes?: string;
}

export interface OfflineSwitchSwimEvent {
  readonly event_id: string;
  readonly type: "switch_swim";
  readonly timestamp: string;
  readonly lake_name?: string;
  readonly swim_name: string;
}

export interface OfflineCatchEvent {
  readonly event_id: string;
  readonly type: "catch";
  readonly timestamp: string;
  readonly caught_at: string;
  readonly lake_name?: string;
  readonly swim_name?: string;
  readonly carp_type: CarpType;
  readonly rod: RodPosition;
  readonly weight_grams: number;
  readonly bait?: string | null;
  readonly rig?: string | null;
  readonly description?: string;
  readonly notes?: string;
}

export interface OfflineEndSessionEvent {
  readonly event_id: string;
  readonly type: "end_session";
  readonly timestamp: string;
  readonly lake_name?: string;
}

export type OfflineQueueEvent =
  | OfflineStartSessionEvent
  | OfflineSwitchSwimEvent
  | OfflineCatchEvent
  | OfflineEndSessionEvent;

export interface OfflineEnvMeta {
  readonly is_test_mode: boolean;
  readonly environment_label: string;
  readonly saved_at: string;
}

export interface DerivedOfflineSession {
  readonly session_id: number | null;
  readonly lake_name: string;
  readonly swim_name: string;
  readonly start_time: string;
  readonly is_offline_only: boolean;
}

const EVENT_TYPE_PRIORITY: Record<OfflineQueueEvent["type"], number> = {
  start_session: 0,
  switch_swim: 1,
  catch: 2,
  end_session: 3,
};

function safeGetItem(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSetItem(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore private-mode / quota errors.
  }
}

function safeRemoveItem(key: string): void {
  try {
    window.localStorage.removeItem(key);
  } catch {
    // Ignore storage removal errors.
  }
}

export function generateOfflineEventId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `off_${crypto.randomUUID()}`;
  }
  return `off_${Date.now()}_${Math.random().toString(16).slice(2, 10)}`;
}

export function loadOfflineQueue(): OfflineQueueEvent[] {
  const raw = safeGetItem(OFFLINE_QUEUE_STORAGE_KEY);
  if (!raw) {
    return [];
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(
      (item): item is OfflineQueueEvent =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as Record<string, unknown>).event_id === "string" &&
        typeof (item as Record<string, unknown>).type === "string",
    );
  } catch {
    return [];
  }
}

export function saveOfflineQueue(events: readonly OfflineQueueEvent[]): void {
  if (events.length === 0) {
    safeRemoveItem(OFFLINE_QUEUE_STORAGE_KEY);
    return;
  }
  safeSetItem(OFFLINE_QUEUE_STORAGE_KEY, JSON.stringify(events));
}

export function loadOfflineContext(): OfflineContextSnapshotDTO | null {
  const raw = safeGetItem(OFFLINE_CONTEXT_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return null;
    }
    const obj = parsed as Record<string, unknown>;
    if (!Array.isArray(obj.known_lakes)) {
      return null;
    }
    return parsed as OfflineContextSnapshotDTO;
  } catch {
    return null;
  }
}

export function saveOfflineContext(snapshot: OfflineContextSnapshotDTO): void {
  safeSetItem(OFFLINE_CONTEXT_STORAGE_KEY, JSON.stringify(snapshot));
}

export function loadOfflineMeta(): OfflineEnvMeta | null {
  const raw = safeGetItem(OFFLINE_META_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return null;
    }
    const obj = parsed as Record<string, unknown>;
    if (typeof obj.environment_label !== "string") {
      return null;
    }
    return {
      is_test_mode: Boolean(obj.is_test_mode),
      environment_label: obj.environment_label,
      saved_at: typeof obj.saved_at === "string" ? obj.saved_at : "",
    };
  } catch {
    return null;
  }
}

export function saveOfflineMeta(meta: OfflineEnvMeta): void {
  safeSetItem(OFFLINE_META_STORAGE_KEY, JSON.stringify(meta));
}

export function loadCachedSessions(): CachedSessionsPayload | null {
  const raw = safeGetItem(CACHED_SESSIONS_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return null;
    }
    const obj = parsed as Record<string, unknown>;
    if (!Array.isArray(obj.items)) {
      return null;
    }
    return {
      items: obj.items as SessionSummaryDTO[],
      total: typeof obj.total === "number" ? obj.total : obj.items.length,
      lakeFilter: typeof obj.lakeFilter === "string" ? obj.lakeFilter : null,
      savedAt: typeof obj.savedAt === "string" ? obj.savedAt : "",
    };
  } catch {
    return null;
  }
}

export function saveCachedSessions(payload: CachedSessionsPayload): void {
  safeSetItem(CACHED_SESSIONS_STORAGE_KEY, JSON.stringify(payload));
}

export function loadCachedConditionsLakes(): ConditionsLakeOption[] | null {
  const raw = safeGetItem(CACHED_CONDITIONS_LAKES_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return null;
    }
    return parsed.filter(
      (item): item is ConditionsLakeOption =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as Record<string, unknown>).lake === "string" &&
        typeof (item as Record<string, unknown>).configured === "boolean",
    );
  } catch {
    return null;
  }
}

export function saveCachedConditionsLakes(lakes: readonly ConditionsLakeOption[]): void {
  safeSetItem(CACHED_CONDITIONS_LAKES_STORAGE_KEY, JSON.stringify(lakes));
}

export function loadCachedAnalyticsSnapshot(): CachedAnalyticsPayload | null {
  const raw = safeGetItem(CACHED_ANALYTICS_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return null;
    }
    const obj = parsed as Record<string, unknown>;
    const snapshot = obj.snapshot;
    if (!snapshot || typeof snapshot !== "object") {
      return null;
    }
    const snapObj = snapshot as Record<string, unknown>;
    if (!snapObj.summary || typeof snapObj.summary !== "object") {
      return null;
    }
    return {
      snapshot: snapshot as AnalyticsSnapshotDTO,
      lakeScope: typeof obj.lakeScope === "string" ? obj.lakeScope : null,
      savedAt: typeof obj.savedAt === "string" ? obj.savedAt : "",
    };
  } catch {
    return null;
  }
}

export function saveCachedAnalyticsSnapshot(payload: CachedAnalyticsPayload): void {
  safeSetItem(CACHED_ANALYTICS_STORAGE_KEY, JSON.stringify(payload));
}

/** Clear all cached offline snapshots & read-only lists (e.g. when locking Private Live Mode). */
export function clearOfflineContextCache(): void {
  safeRemoveItem(OFFLINE_CONTEXT_STORAGE_KEY);
  safeRemoveItem(OFFLINE_META_STORAGE_KEY);
  safeRemoveItem(CACHED_SESSIONS_STORAGE_KEY);
  safeRemoveItem(CACHED_CONDITIONS_LAKES_STORAGE_KEY);
  safeRemoveItem(CACHED_ANALYTICS_STORAGE_KEY);
}

/** Sort offline events chronologically matching src/utils/offline_sync.py priority rules. */
export function sortOfflineEventsChronologically(
  events: readonly OfflineQueueEvent[],
): OfflineQueueEvent[] {
  return [...events]
    .map((event, index) => ({ event, index }))
    .sort((a, b) => {
      const tsA = a.event.timestamp || "";
      const tsB = b.event.timestamp || "";
      const cmp = tsA.localeCompare(tsB);
      if (cmp !== 0) {
        return cmp;
      }
      const prioDiff = EVENT_TYPE_PRIORITY[a.event.type] - EVENT_TYPE_PRIORITY[b.event.type];
      if (prioDiff !== 0) {
        return prioDiff;
      }
      return a.index - b.index;
    })
    .map((entry) => entry.event);
}

/** Remove only server-confirmed clearable event IDs while preserving failed events. */
export function removeClearableEvents(
  queue: readonly OfflineQueueEvent[],
  clearableIds: readonly string[],
): OfflineQueueEvent[] {
  if (clearableIds.length === 0) {
    return [...queue];
  }
  const clearSet = new Set(clearableIds);
  return queue.filter((event) => !clearSet.has(event.event_id));
}

/** Build typed offline event payloads conforming strictly to src/utils/offline_sync.py. */
export function createStartSessionEvent(params: {
  readonly lakeName: string;
  readonly swimName: string;
  readonly startTime?: string;
  readonly notes?: string;
}): OfflineStartSessionEvent {
  return {
    event_id: generateOfflineEventId(),
    type: "start_session",
    timestamp: params.startTime || toLocalIsoMinute(),
    lake_name: params.lakeName.trim(),
    swim_name: params.swimName.trim(),
    ...(params.notes?.trim() ? { notes: params.notes.trim() } : {}),
  };
}

export function createSwitchSwimEvent(params: {
  readonly lakeName?: string;
  readonly swimName: string;
  readonly switchedAt?: string;
}): OfflineSwitchSwimEvent {
  return {
    event_id: generateOfflineEventId(),
    type: "switch_swim",
    timestamp: params.switchedAt || toLocalIsoMinute(),
    ...(params.lakeName?.trim() ? { lake_name: params.lakeName.trim() } : {}),
    swim_name: params.swimName.trim(),
  };
}

export function createCatchEvent(params: {
  readonly lakeName?: string;
  readonly swimName?: string;
  readonly carpType: CarpType;
  readonly rod: RodPosition;
  readonly weightGrams: number;
  readonly caughtAt?: string;
  readonly bait?: string | null;
  readonly rig?: string | null;
  readonly description?: string;
  readonly notes?: string;
}): OfflineCatchEvent {
  const ts = params.caughtAt || toLocalIsoMinute();
  return {
    event_id: generateOfflineEventId(),
    type: "catch",
    timestamp: ts,
    caught_at: ts,
    ...(params.lakeName?.trim() ? { lake_name: params.lakeName.trim() } : {}),
    ...(params.swimName?.trim() ? { swim_name: params.swimName.trim() } : {}),
    carp_type: params.carpType,
    rod: params.rod,
    weight_grams: Math.trunc(params.weightGrams),
    bait: params.bait?.trim() ? params.bait.trim() : null,
    rig: params.rig?.trim() ? params.rig.trim() : null,
    ...(params.description?.trim() ? { description: params.description.trim() } : {}),
    ...(params.notes?.trim() ? { notes: params.notes.trim() } : {}),
  };
}

export function createEndSessionEvent(params?: {
  readonly lakeName?: string;
  readonly endTime?: string;
}): OfflineEndSessionEvent {
  return {
    event_id: generateOfflineEventId(),
    type: "end_session",
    timestamp: params?.endTime || toLocalIsoMinute(),
    ...(params?.lakeName?.trim() ? { lake_name: params.lakeName.trim() } : {}),
  };
}

/**
 * Derive the effective active session state by folding chronologically ordered queued events
 * onto the server/cached active session.
 */
export function deriveEffectiveOfflineSession(
  baseActiveSession: ActiveSessionSummary | OfflineContextSnapshotDTO["active_session"] | null | undefined,
  queue: readonly OfflineQueueEvent[],
): DerivedOfflineSession | null {
  let current: DerivedOfflineSession | null = null;

  if (baseActiveSession) {
    if ("session_id" in baseActiveSession) {
      current = {
        session_id: baseActiveSession.session_id,
        lake_name: baseActiveSession.lake_name,
        swim_name: baseActiveSession.swim_name,
        start_time: baseActiveSession.start_time,
        is_offline_only: false,
      };
    } else {
      current = {
        session_id: baseActiveSession.id,
        lake_name: baseActiveSession.lake_name,
        swim_name: baseActiveSession.active_stint?.swim_name ?? "",
        start_time: baseActiveSession.start_time,
        is_offline_only: false,
      };
    }
  }

  const ordered = sortOfflineEventsChronologically(queue);
  for (const ev of ordered) {
    if (ev.type === "start_session") {
      current = {
        session_id: null,
        lake_name: ev.lake_name,
        swim_name: ev.swim_name,
        start_time: ev.timestamp,
        is_offline_only: true,
      };
    } else if (ev.type === "switch_swim") {
      current = current
        ? { ...current, swim_name: ev.swim_name }
        : {
            session_id: null,
            lake_name: ev.lake_name ?? "",
            swim_name: ev.swim_name,
            start_time: ev.timestamp,
            is_offline_only: true,
          };
    } else if (ev.type === "end_session") {
      current = null;
    }
  }

  return current;
}

/** Return queued catch events belonging to the active session (newest first). */
export function deriveQueuedCatchesForActiveSession(
  queue: readonly OfflineQueueEvent[],
  activeLakeName: string | null | undefined,
): OfflineCatchEvent[] {
  const ordered = sortOfflineEventsChronologically(queue);
  // Only show catches logged after the most recent end_session event.
  let startIndex = 0;
  for (let i = ordered.length - 1; i >= 0; i -= 1) {
    if (ordered[i]?.type === "end_session") {
      startIndex = i + 1;
      break;
    }
  }
  const activeLakeNorm = activeLakeName?.trim().toLowerCase() ?? "";
  return ordered
    .slice(startIndex)
    .filter((ev): ev is OfflineCatchEvent => {
      if (ev.type !== "catch") {
        return false;
      }
      if (!activeLakeNorm || !ev.lake_name) {
        return true;
      }
      return ev.lake_name.trim().toLowerCase() === activeLakeNorm;
    })
    .reverse();
}

/** Build an offline-boot BootstrapResponse from cached Live/Test context snapshot. */
export function buildColdBootOfflineBootstrap(
  snapshot: OfflineContextSnapshotDTO,
  meta: OfflineEnvMeta | null,
): BootstrapResponse {
  const isTestMode = meta?.is_test_mode ?? false;
  const envLabel = meta?.environment_label || (isTestMode ? "Test" : "Live");
  const active = snapshot.active_session;

  return {
    public_demo_enabled: false,
    require_owner_auth: false,
    is_locked: false,
    is_demo_mode: false,
    is_test_mode: isTestMode,
    owner_unlock_configured: true,
    environment_label: envLabel,
    status: {
      storage: "Offline Local Queue",
      media: "Attach photos once online",
      nlq: "Offline",
    },
    active_session: active
      ? {
          id: active.session_id,
          lake_name: active.lake_name,
          start_time: active.start_time,
          end_time: null,
          notes: "",
          active_stint: active.swim_name
            ? {
                id: 0,
                session_id: active.session_id,
                swim_name: active.swim_name,
                started_at: active.start_time,
                ended_at: null,
              }
            : null,
        }
      : null,
    tackle: {
      lakes: snapshot.known_lakes,
      swims_by_lake: snapshot.known_swims_by_lake,
      baits: snapshot.known_baits,
      rigs: snapshot.known_rigs,
    },
    demo_nlq_remaining: null,
  };
}

/** Format a human-readable emerald reconnect toast summarizing synced offline items. */
export function formatSyncToastMessage(
  report: OfflineSyncResponseDTO,
  weightUnit: WeightUnit,
): string | null {
  const parts: string[] = [];

  if (report.synced_count > 0) {
    const syncedCatches = report.synced.filter((item) => item.event_type === "catch");
    if (syncedCatches.length === 1 && report.synced_count === 1) {
      const c = syncedCatches[0]!;
      const weightText =
        c.weight_grams != null ? `${formatWeight(c.weight_grams, weightUnit, false)} ` : "";
      const species = c.carp_type ?? "Carp";
      parts.push(`Synced ${weightText}${species} catch`);
    } else if (syncedCatches.length > 0 && syncedCatches.length === report.synced_count) {
      const weights = syncedCatches
        .map((c) => (c.weight_grams != null ? formatWeight(c.weight_grams, weightUnit, false) : null))
        .filter((w): w is string => Boolean(w));
      const detail = weights.length > 0 && weights.length <= 2 ? ` (${weights.join(", ")})` : "";
      parts.push(`Synced ${syncedCatches.length} offline catches${detail}`);
    } else {
      const noun = report.synced_count === 1 ? "offline entry" : "offline entries";
      parts.push(`Synced ${report.synced_count} ${noun}`);
    }
  }

  if (report.duplicate_count > 0) {
    const dupNoun = report.duplicate_count === 1 ? "duplicate" : "duplicates";
    parts.push(`${report.duplicate_count} ${dupNoun} already saved`);
  }

  if (report.failed_count > 0) {
    const failNoun = report.failed_count === 1 ? "item" : "items";
    parts.push(`${report.failed_count} ${failNoun} need attention`);
  }

  return parts.length > 0 ? parts.join(" • ") : null;
}
