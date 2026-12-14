/* Dad Fishing PWA — Lightweight Service Worker for Offline Bankside Fallback */

const CACHE_NAME = "dad-fishing-pwa-v1";
const OFFLINE_URL = "/app/static/offline.html";
const PRECACHE_URLS = [
  OFFLINE_URL,
  "/app/static/manifest.json",
  "/app/static/icon-180.png",
  "/app/static/icon-192.png",
  "/app/static/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_URLS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== CACHE_NAME)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Never intercept Streamlit WebSocket or internal runtime endpoints.
  if (url.pathname.startsWith("/_stcore/")) {
    return;
  }

  // Serve precached static PWA assets cache-first for instant offline loads.
  if (PRECACHE_URLS.includes(url.pathname)) {
    event.respondWith(
      caches.match(request).then((cached) => cached || fetch(request))
    );
    return;
  }

  // For full page navigations (e.g. tapping Home Screen icon at "/"),
  // try network first and fall back cleanly to offline.html when offline.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(() => caches.match(OFFLINE_URL))
    );
  }
});