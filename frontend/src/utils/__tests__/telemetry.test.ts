import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DemoTelemetryTracker,
  NO_TELEMETRY_COOKIE_NAME,
  NO_TELEMETRY_STORAGE_KEY,
  isTelemetryOptedOut,
  syncTelemetryOptOutFromUrl,
  type DemoTelemetryBeaconPayload,
} from "../telemetry";

function clearTelemetryCookie(): void {
  document.cookie = `${NO_TELEMETRY_COOKIE_NAME}=; Path=/; Max-Age=0; SameSite=Lax`;
}

describe("DemoTelemetryTracker & opt-out helpers", () => {
  beforeEach(() => {
    window.localStorage.clear();
    clearTelemetryCookie();
    window.history.replaceState(null, "", "/");
    Object.defineProperty(document, "visibilityState", {
      value: "visible",
      configurable: true,
    });
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("persists ?notrack=1 and clears ?notrack=0 while removing the query param from URL", () => {
    window.history.replaceState(null, "", "/explore?notrack=1&foo=bar#section");
    expect(syncTelemetryOptOutFromUrl()).toBe(true);
    expect(window.localStorage.getItem(NO_TELEMETRY_STORAGE_KEY)).toBe("1");
    expect(document.cookie).toContain(`${NO_TELEMETRY_COOKIE_NAME}=1`);
    expect(window.location.search).toBe("?foo=bar");
    expect(window.location.hash).toBe("#section");
    expect(isTelemetryOptedOut()).toBe(true);

    window.history.replaceState(null, "", "/?notrack=0");
    expect(syncTelemetryOptOutFromUrl()).toBe(false);
    expect(window.localStorage.getItem(NO_TELEMETRY_STORAGE_KEY)).toBeNull();
    expect(isTelemetryOptedOut()).toBe(false);
  });

  it("tracks visible-only dwell time, deduplicates consecutive events, and flushes on visibilitychange/pagehide", () => {
    let fakeNow = 1000;
    const sent: Array<{ payload: DemoTelemetryBeaconPayload; isUnload: boolean }> = [];
    const tracker = new DemoTelemetryTracker({
      now: () => fakeNow,
      flushIntervalMs: 30_000,
      send: (payload, isUnload) => {
        sent.push({ payload, isUnload });
      },
    });

    tracker.start();
    tracker.track("tab_view", "log");
    tracker.track("tab_view", "log"); // duplicate suppressed
    tracker.track("tab_view", "explore");

    // 15s visible -> switch to hidden (flushes 15s + 2 events)
    fakeNow += 15_000;
    Object.defineProperty(document, "visibilityState", {
      value: "hidden",
      configurable: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));

    expect(sent).toHaveLength(1);
    expect(sent[0]?.isUnload).toBe(true);
    expect(sent[0]?.payload.active_seconds).toBe(15);
    expect(sent[0]?.payload.events).toEqual([
      { event_type: "tab_view", target: "log" },
      { event_type: "tab_view", target: "explore" },
    ]);

    // 60s spent hidden must NOT count toward dwell time
    fakeNow += 60_000;
    Object.defineProperty(document, "visibilityState", {
      value: "visible",
      configurable: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));

    // 20s visible again -> pagehide flushes total 35s
    fakeNow += 20_000;
    window.dispatchEvent(new Event("pagehide"));
    expect(sent).toHaveLength(2);
    expect(sent[1]?.payload.active_seconds).toBe(35);

    tracker.stop();
  });

  it("does not track or flush when opted out", () => {
    window.localStorage.setItem(NO_TELEMETRY_STORAGE_KEY, "1");
    const sendSpy = vi.fn();
    const tracker = new DemoTelemetryTracker({ send: sendSpy });

    tracker.start();
    tracker.track("tab_view", "explore");
    tracker.flush(true);
    tracker.stop();

    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("swallows network errors silently when using default fetch transport", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("offline"));
    const tracker = new DemoTelemetryTracker({ flushIntervalMs: 30_000 });

    tracker.start();
    tracker.track("tab_view", "conditions");
    tracker.flush(false);
    tracker.stop();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/telemetry/beacon",
      expect.objectContaining({ method: "POST", keepalive: true }),
    );
  });
});
