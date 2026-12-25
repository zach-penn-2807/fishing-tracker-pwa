import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type BootstrapResponse = components["schemas"]["BootstrapResponseDTO"];
export type ActiveSessionSummary = components["schemas"]["ActiveSessionSummaryDTO"];
export type ActiveStintSummary = components["schemas"]["ActiveStintSummaryDTO"];
export type OwnerUnlockResponse = components["schemas"]["OwnerUnlockResponseDTO"];
export type OwnerLockResponse = components["schemas"]["OwnerLockResponseDTO"];
export type LockoutStatus = components["schemas"]["LockoutStatusDTO"];
export type ConditionsLakesResponse = components["schemas"]["ConditionsLakesResponseDTO"];
export type ConditionsLakeOption = components["schemas"]["ConditionsLakeOptionDTO"];
export type ConditionsResponse = components["schemas"]["ConditionsResponseDTO"];

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly retryAfterSeconds: number | null;
  readonly payload: unknown;

  constructor(
    status: number,
    detail: string,
    options?: { retryAfterSeconds?: number | null; payload?: unknown },
  ) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.retryAfterSeconds = options?.retryAfterSeconds ?? null;
    this.payload = options?.payload ?? null;
  }
}

export function extractErrorMessage(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    if (typeof record.message === "string" && record.message.trim()) {
      return record.message.trim();
    }
    if (typeof record.detail === "string" && record.detail.trim()) {
      return record.detail.trim();
    }
  }
  return fallback;
}

export function parseRetryAfter(response: Response): number | null {
  const raw = response.headers.get("retry-after");
  if (!raw) {
    return null;
  }
  const parsed = Number.parseInt(raw.trim(), 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

export function toApiError(response: Response, payload: unknown): ApiError {
  const defaultMessages: Record<number, string> = {
    400: "Invalid request.",
    401: "Owner authentication required.",
    403: "This action is not permitted in the current mode.",
    404: "Requested record was not found.",
    409: "Conflict with existing data.",
    413: "Uploaded file is too large (10 MB maximum).",
    429: "Too many requests. Please wait and try again.",
    503: "Service temporarily unavailable.",
  };
  const fallback =
    defaultMessages[response.status] ?? `Request failed (HTTP ${response.status}).`;
  return new ApiError(response.status, extractErrorMessage(payload, fallback), {
    retryAfterSeconds: parseRetryAfter(response),
    payload,
  });
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

/** Subscribe to mid-session 401 responses on protected API routes so the shell can re-lock cleanly. */
export function onUnauthorizedResponse(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

const authRedirectMiddleware: Middleware = {
  async onResponse({ request, response }) {
    if (response.status === 401) {
      let pathname = "";
      try {
        pathname = new URL(request.url, window.location.origin).pathname;
      } catch {
        pathname = request.url;
      }
      // Wrong passphrase on /api/auth/unlock is handled inline by the lock form.
      if (pathname !== "/api/auth/unlock") {
        for (const listener of unauthorizedListeners) {
          listener();
        }
      }
    }
    return response;
  },
};

const resolvedBaseUrl =
  typeof window !== "undefined" &&
  window.location?.origin &&
  window.location.origin !== "null"
    ? window.location.origin
    : "";

export const apiClient = createClient<paths>({
  baseUrl: resolvedBaseUrl,
  credentials: "same-origin",
  fetch: (input) => globalThis.fetch(input),
});

apiClient.use(authRedirectMiddleware);
