export const CACHE_PREFIX = "carp-radar-shell-";
export const LEGACY_CACHE_PREFIX = "dad-fishing-pwa-";

export function shouldDeleteCacheKey(key: string, activeCacheName: string): boolean {
  if (key.startsWith(LEGACY_CACHE_PREFIX)) {
    return true;
  }
  return key.startsWith(CACHE_PREFIX) && key !== activeCacheName;
}
