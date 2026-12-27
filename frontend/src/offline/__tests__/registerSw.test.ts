import { afterEach, describe, expect, it, vi } from "vitest";
import {
  registerCarpRadarServiceWorker,
  resetServiceWorkerRegistrationForTests,
} from "../registerSw";

describe("registerCarpRadarServiceWorker", () => {
  afterEach(() => {
    resetServiceWorkerRegistrationForTests();
    vi.restoreAllMocks();
  });

  it("skips registration in Public Demo Mode and Locked mode", async () => {
    const registerMock = vi.fn().mockResolvedValue({ scope: "/" });
    Object.defineProperty(navigator, "serviceWorker", {
      value: { register: registerMock },
      configurable: true,
    });

    await registerCarpRadarServiceWorker({ isDemoMode: true, isLocked: false });
    await registerCarpRadarServiceWorker({ isDemoMode: false, isLocked: true });

    expect(registerMock).not.toHaveBeenCalled();
  });

  it("registers root-scoped /sw.js once in authenticated Live/Test mode", async () => {
    const registerMock = vi.fn().mockResolvedValue({ scope: "/" });
    Object.defineProperty(navigator, "serviceWorker", {
      value: { register: registerMock },
      configurable: true,
    });

    const first = await registerCarpRadarServiceWorker({ isDemoMode: false, isLocked: false });
    const second = await registerCarpRadarServiceWorker({ isDemoMode: false, isLocked: false });

    expect(registerMock).toHaveBeenCalledTimes(1);
    expect(registerMock).toHaveBeenCalledWith("/sw.js", { scope: "/" });
    expect(first).toEqual({ scope: "/" });
    expect(second).toEqual({ scope: "/" });
  });
});
