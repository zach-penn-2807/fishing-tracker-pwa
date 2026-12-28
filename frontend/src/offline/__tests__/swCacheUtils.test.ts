import { describe, expect, it } from "vitest";
import { CACHE_PREFIX, LEGACY_CACHE_PREFIX, shouldDeleteCacheKey } from "../swCacheUtils";

describe("shouldDeleteCacheKey", () => {
  const activeCacheName = `${CACHE_PREFIX}12345678`;

  it("keeps the active Carp Radar shell cache", () => {
    expect(shouldDeleteCacheKey(activeCacheName, activeCacheName)).toBe(false);
  });

  it("deletes older Carp Radar shell caches", () => {
    expect(shouldDeleteCacheKey(`${CACHE_PREFIX}oldhash0`, activeCacheName)).toBe(true);
  });

  it("purges legacy Streamlit PWA caches on cutover", () => {
    expect(shouldDeleteCacheKey(`${LEGACY_CACHE_PREFIX}v1`, activeCacheName)).toBe(true);
    expect(shouldDeleteCacheKey(`${LEGACY_CACHE_PREFIX}v2`, activeCacheName)).toBe(true);
  });

  it("leaves unrelated browser caches untouched", () => {
    expect(shouldDeleteCacheKey("other-app-v1", activeCacheName)).toBe(false);
  });
});
