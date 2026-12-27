/**
 * Service Worker registration helper for Carp Radar PWA.
 *
 * Registers root-scoped /sw.js ONLY in authenticated Live/Test modes.
 * Public Demo Mode and Locked mode intentionally skip SW registration so
 * portfolio visitors stay online-only and never cache private shell state.
 */

let registrationPromise: Promise<ServiceWorkerRegistration | null> | null = null;

export function registerCarpRadarServiceWorker(options: {
  readonly isDemoMode: boolean;
  readonly isLocked: boolean;
}): Promise<ServiceWorkerRegistration | null> {
  if (typeof window === "undefined" || typeof navigator === "undefined") {
    return Promise.resolve(null);
  }
  if (!("serviceWorker" in navigator)) {
    return Promise.resolve(null);
  }
  if (options.isDemoMode || options.isLocked) {
    return Promise.resolve(null);
  }
  if (registrationPromise) {
    return registrationPromise;
  }

  registrationPromise = navigator.serviceWorker
    .register("/sw.js", { scope: "/" })
    .catch(() => {
      registrationPromise = null;
      return null;
    });

  return registrationPromise;
}

export function resetServiceWorkerRegistrationForTests(): void {
  registrationPromise = null;
}
