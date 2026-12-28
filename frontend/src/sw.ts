/// <reference lib="webworker" />

import { CACHE_PREFIX, shouldDeleteCacheKey } from "./offline/swCacheUtils";

declare const self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: ReadonlyArray<string | { url: string; revision?: string | null }>;
};

interface PrecacheEntry {
  readonly url: string;
  readonly revision: string;
}

function normalizeManifest(
  rawEntries: ReadonlyArray<string | { url: string; revision?: string | null }>,
): readonly PrecacheEntry[] {
  const seen = new Set<string>();
  const normalized: PrecacheEntry[] = [];

  for (const entry of rawEntries) {
    const rawUrl = typeof entry === "string" ? entry : entry.url;
    const rev = typeof entry === "string" ? "" : (entry.revision ?? "");
    const cleanUrl = rawUrl.startsWith("/") ? rawUrl : `/${rawUrl}`;
    if (seen.has(cleanUrl)) {
      continue;
    }
    seen.add(cleanUrl);
    normalized.push({ url: cleanUrl, revision: rev });
  }

  return normalized;
}

function hashManifestVersion(entries: readonly PrecacheEntry[]): string {
  let hash = 2166136261;
  for (const entry of entries) {
    const token = `${entry.url}@${entry.revision}|`;
    for (let i = 0; i < token.length; i += 1) {
      hash ^= token.charCodeAt(i);
      hash = Math.imul(hash, 16777619);
    }
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

const PRECACHE_ENTRIES = normalizeManifest(self.__WB_MANIFEST ?? []);
const PRECACHE_URLS = new Set<string>(PRECACHE_ENTRIES.map((e) => e.url));
const CACHE_NAME = `${CACHE_PREFIX}${hashManifestVersion(PRECACHE_ENTRIES)}`;

self.addEventListener("install", (event: ExtendableEvent) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      const urls = Array.from(PRECACHE_URLS);
      if (urls.length > 0) {
        await cache.addAll(urls);
      }
    }),
  );
  void self.skipWaiting();
});

self.addEventListener("activate", (event: ExtendableEvent) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => shouldDeleteCacheKey(key, CACHE_NAME))
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event: FetchEvent) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Strictly network-only for API endpoints and legacy Streamlit internals:
  // never cache private auth cookies, DB records, or photos in SW cache.
  if (
    url.pathname === "/api" ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/_stcore/") ||
    url.pathname === "/sw.js"
  ) {
    return;
  }

  // Serve precached shell assets (hashed JS/CSS, self-hosted .woff2 fonts, icons, manifest) cache-first.
  if (PRECACHE_URLS.has(url.pathname)) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async (cache) => {
        const cached = await cache.match(url.pathname);
        if (cached) {
          return cached;
        }
        const networkResponse = await fetch(request);
        if (networkResponse.ok) {
          void cache.put(url.pathname, networkResponse.clone());
        }
        return networkResponse;
      }),
    );
    return;
  }

  // For SPA page navigations (e.g. tapping Home Screen icon at "/" or deep route "/sessions"),
  // prefer fresh network HTML and fall back cleanly to precached "/index.html" when offline.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(async () => {
        const cache = await caches.open(CACHE_NAME);
        const fallback =
          (await cache.match("/index.html")) ?? (await caches.match("/"));
        return (
          fallback ??
          new Response("Offline — Carp Radar shell not yet cached.", {
            status: 503,
            headers: { "Content-Type": "text/plain; charset=utf-8" },
          })
        );
      }),
    );
  }
});
