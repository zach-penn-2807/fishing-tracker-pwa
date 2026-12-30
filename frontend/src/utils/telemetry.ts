export const NO_TELEMETRY_STORAGE_KEY = "carp_radar_no_telemetry";
export const NO_TELEMETRY_COOKIE_NAME = "carp_radar_no_telemetry";
export const TELEMETRY_BEACON_ENDPOINT = "/api/telemetry/beacon";
export const TELEMETRY_FLUSH_INTERVAL_MS = 30_000;
export const TELEMETRY_MAX_EVENTS_PER_FLUSH = 20;
export const TELEMETRY_MAX_ACTIVE_SECONDS = 4 * 60 * 60;

export type DemoTelemetryEventType = "tab_view" | "subtab_view" | "banner_quick_jump";

export type DemoTelemetryTarget =
  | "log"
  | "sessions"
  | "explore"
  | "conditions"
  | "more"
  | "explore:ask"
  | "explore:stats"
  | "explore:compare"
  | "explore:filter"
  | "explore:gallery"
  | "banner:sessions"
  | "banner:explore"
  | "banner:conditions";

export interface DemoTelemetryEvent {
  readonly event_type: DemoTelemetryEventType;
  readonly target: DemoTelemetryTarget;
}

export interface DemoTelemetryBeaconPayload {
  readonly active_seconds: number;
  readonly events: readonly DemoTelemetryEvent[];
  readonly referrer?: string;
  readonly landing_path?: string;
}

export interface DemoTelemetryOptions {
  readonly endpoint?: string;
  readonly flushIntervalMs?: number;
  readonly now?: () => number;
  readonly send?: (payload: DemoTelemetryBeaconPayload, isUnload: boolean) => void;
}

function readCookie(name: string): string | null {
  try {
    const prefix = `${name}=`;
    for (const part of document.cookie.split(";")) {
      const trimmed = part.trim();
      if (trimmed.startsWith(prefix)) {
        return trimmed.slice(prefix.length);
      }
    }
  } catch {
    // Ignore cookie access errors.
  }
  return null;
}

function setOptOutCookie(enabled: boolean): void {
  try {
    if (enabled) {
      document.cookie = `${NO_TELEMETRY_COOKIE_NAME}=1; Path=/; Max-Age=31536000; SameSite=Lax`;
    } else {
      document.cookie = `${NO_TELEMETRY_COOKIE_NAME}=; Path=/; Max-Age=0; SameSite=Lax`;
    }
  } catch {
    // Ignore cookie restrictions.
  }
}

function setOptOutStorage(enabled: boolean): void {
  try {
    if (enabled) {
      window.localStorage.setItem(NO_TELEMETRY_STORAGE_KEY, "1");
    } else {
      window.localStorage.removeItem(NO_TELEMETRY_STORAGE_KEY);
    }
  } catch {
    // Ignore storage restrictions.
  }
}

/**
 * Inspect `?notrack=1` or `?notrack=0` on initial boot, persist opt-out in both
 * localStorage and a first-party cookie, and remove the query flag from the URL.
 */
export function syncTelemetryOptOutFromUrl(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  try {
    const url = new URL(window.location.href);
    const param = url.searchParams.get("notrack");
    if (param === "1" || param === "true") {
      setOptOutStorage(true);
      setOptOutCookie(true);
      url.searchParams.delete("notrack");
      const clean = `${url.pathname}${url.search}${url.hash}`;
      window.history.replaceState(null, "", clean || "/");
      return true;
    }
    if (param === "0" || param === "false") {
      setOptOutStorage(false);
      setOptOutCookie(false);
      url.searchParams.delete("notrack");
      const clean = `${url.pathname}${url.search}${url.hash}`;
      window.history.replaceState(null, "", clean || "/");
      return false;
    }
  } catch {
    // Ignore malformed URLs or history restrictions.
  }
  return isTelemetryOptedOut();
}

export function isTelemetryOptedOut(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  try {
    if (window.localStorage.getItem(NO_TELEMETRY_STORAGE_KEY) === "1") {
      // Keep cookie mirrored so server-side Demo hooks stay suppressed too.
      if (readCookie(NO_TELEMETRY_COOKIE_NAME) !== "1") {
        setOptOutCookie(true);
      }
      return true;
    }
  } catch {
    // Fall through to cookie check.
  }
  return readCookie(NO_TELEMETRY_COOKIE_NAME) === "1";
}

function defaultSendBeacon(
  endpoint: string,
  payload: DemoTelemetryBeaconPayload,
  isUnload: boolean,
): void {
  const body = JSON.stringify(payload);
  try {
    if (
      isUnload &&
      typeof navigator !== "undefined" &&
      typeof navigator.sendBeacon === "function"
    ) {
      const blob = new Blob([body], { type: "application/json" });
      if (navigator.sendBeacon(endpoint, blob)) {
        return;
      }
    }
    void globalThis
      .fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        credentials: "same-origin",
        keepalive: true,
      })
      .catch(() => {
        // Fail-soft: telemetry must never disrupt Demo UX.
      });
  } catch {
    // Fail-soft: ignore browser send errors silently.
  }
}

/**
 * Lightweight, Demo-only tracker measuring active-visible dwell seconds and
 * deduplicated tab/subtab navigation events without impacting Live/Test modes.
 */
export class DemoTelemetryTracker {
  private readonly endpoint: string;
  private readonly flushIntervalMs: number;
  private readonly now: () => number;
  private readonly send: (payload: DemoTelemetryBeaconPayload, isUnload: boolean) => void;

  private started = false;
  private intervalId: ReturnType<typeof setInterval> | null = null;
  private visibleSinceMs: number | null = null;
  private accumulatedVisibleMs = 0;
  private lastFlushedSeconds = -1;
  private pendingEvents: DemoTelemetryEvent[] = [];
  private lastEventKey = "";
  private sentInitialMeta = false;

  constructor(options: DemoTelemetryOptions = {}) {
    this.endpoint = options.endpoint ?? TELEMETRY_BEACON_ENDPOINT;
    this.flushIntervalMs = options.flushIntervalMs ?? TELEMETRY_FLUSH_INTERVAL_MS;
    this.now = options.now ?? (() => Date.now());
    this.send =
      options.send ??
      ((payload, isUnload) => defaultSendBeacon(this.endpoint, payload, isUnload));
  }

  private readonly handleVisibilityChange = (): void => {
    if (document.visibilityState === "visible") {
      this.resumeTimer();
    } else {
      this.pauseTimer();
      this.flush(true);
    }
  };

  private readonly handlePageHide = (): void => {
    this.pauseTimer();
    this.flush(true);
  };

  private resumeTimer(): void {
    if (this.visibleSinceMs === null) {
      this.visibleSinceMs = this.now();
    }
  }

  private pauseTimer(): void {
    if (this.visibleSinceMs !== null) {
      const elapsed = Math.max(0, this.now() - this.visibleSinceMs);
      this.accumulatedVisibleMs += elapsed;
      this.visibleSinceMs = null;
    }
  }

  private getActiveSeconds(): number {
    let totalMs = this.accumulatedVisibleMs;
    if (this.visibleSinceMs !== null) {
      totalMs += Math.max(0, this.now() - this.visibleSinceMs);
    }
    const seconds = Math.floor(totalMs / 1000);
    return Math.max(0, Math.min(TELEMETRY_MAX_ACTIVE_SECONDS, seconds));
  }

  start(): void {
    if (this.started || typeof window === "undefined" || isTelemetryOptedOut()) {
      return;
    }
    this.started = true;
    if (typeof document !== "undefined" && document.visibilityState === "visible") {
      this.resumeTimer();
    }
    document.addEventListener("visibilitychange", this.handleVisibilityChange);
    window.addEventListener("pagehide", this.handlePageHide);
    this.intervalId = setInterval(() => {
      if (this.pendingEvents.length > 0 || document.visibilityState === "visible") {
        this.flush(false);
      }
    }, this.flushIntervalMs);
  }

  stop(): void {
    if (!this.started) {
      return;
    }
    this.pauseTimer();
    this.flush(true);
    this.started = false;
    if (this.intervalId !== null) {
      clearInterval(this.intervalId);
      this.intervalId = null;
    }
    if (typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", this.handleVisibilityChange);
    }
    if (typeof window !== "undefined") {
      window.removeEventListener("pagehide", this.handlePageHide);
    }
  }

  track(eventType: DemoTelemetryEventType, target: DemoTelemetryTarget): void {
    if (!this.started || isTelemetryOptedOut()) {
      return;
    }
    const key = `${eventType}:${target}`;
    if (key === this.lastEventKey) {
      return;
    }
    this.lastEventKey = key;
    this.pendingEvents.push({ event_type: eventType, target });
    if (this.pendingEvents.length >= TELEMETRY_MAX_EVENTS_PER_FLUSH) {
      this.flush(false);
    }
  }

  flush(isUnload = false): void {
    if (!this.started || isTelemetryOptedOut()) {
      return;
    }
    const activeSeconds = this.getActiveSeconds();
    const eventsToSend = this.pendingEvents.splice(0, TELEMETRY_MAX_EVENTS_PER_FLUSH);
    if (eventsToSend.length === 0 && activeSeconds <= this.lastFlushedSeconds) {
      return;
    }
    this.lastFlushedSeconds = activeSeconds;

    let payload: DemoTelemetryBeaconPayload = {
      active_seconds: activeSeconds,
      events: eventsToSend,
    };
    if (!this.sentInitialMeta && typeof window !== "undefined") {
      this.sentInitialMeta = true;
      const referrer =
        typeof document !== "undefined" && document.referrer
          ? document.referrer.slice(0, 512)
          : undefined;
      payload = {
        ...payload,
        ...(referrer ? { referrer } : {}),
        landing_path: window.location.pathname.slice(0, 128),
      };
    }

    this.send(payload, isUnload);
  }
}
