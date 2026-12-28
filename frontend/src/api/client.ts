import createClient, { type Middleware } from "openapi-fetch";
import {
  buildExportQueryParams,
  extractDownloadFilename,
  type ExportFilterValues,
} from "../tabs/more/moreUtils";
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
export type ConditionsReportDTO = components["schemas"]["ConditionsReportDTO"];
export type SpawningEstimateDTO = components["schemas"]["SpawningEstimateDTO"];
export type LakeLocationDTO = components["schemas"]["LakeLocationDTO"];
export type LakeLocationPostcodeRequest = components["schemas"]["LakeLocationPostcodeRequest"];
export type LakeLocationManualRequest = components["schemas"]["LakeLocationManualRequest"];
export type AnalyticsSnapshotDTO = components["schemas"]["AnalyticsSnapshotDTO"];
export type EffortSummaryDTO = components["schemas"]["EffortSummaryDTO"];
export type CategoryStatDTO = components["schemas"]["CategoryStatDTO"];
export type PBPointDTO = components["schemas"]["PBPointDTO"];
export type HourlyBiteBucketDTO = components["schemas"]["HourlyBiteBucketDTO"];
export type BaitRigCellDTO = components["schemas"]["BaitRigCellDTO"];
export type NLQPresetDTO = components["schemas"]["NLQPresetDTO"];
export type NLQPresetsResponseDTO = components["schemas"]["NLQPresetsResponseDTO"];
export type NLQPresetRunRequest = components["schemas"]["NLQPresetRunRequest"];
export type NLQAskRequest = components["schemas"]["NLQAskRequest"];
export type NLQResponseDTO = components["schemas"]["NLQResponseDTO"];
export type ComparisonResponseDTO = components["schemas"]["ComparisonResponseDTO"];
export type ComparisonSideDTO = components["schemas"]["ComparisonSideDTO"];
export type RodSplitDTO = components["schemas"]["RodSplitDTO"];
export type ComparisonMode = ComparisonResponseDTO["mode"];

export type SwimStintDTO = components["schemas"]["SwimStintDTO"];
export type CatchDTO = components["schemas"]["CatchDTO"];
export type PaginatedCatchesDTO = components["schemas"]["PaginatedCatchesDTO"];
export type CatchSortBy = "caught_at_desc" | "caught_at_asc" | "weight_desc";
export type CarpType = CatchDTO["carp_type"];
export type RodPosition = CatchDTO["rod"];
export type SessionSummaryDTO = components["schemas"]["SessionSummaryDTO"];
export type PaginatedSessionsDTO = components["schemas"]["PaginatedSessionsDTO"];
export type SessionDetailDTO = components["schemas"]["SessionDetailDTO"];
export type TackleOptionsDTO = components["schemas"]["TackleOptionsDTO"];
export type SessionCreateRequest = components["schemas"]["SessionCreateRequest"];
export type SessionUpdateRequest = components["schemas"]["SessionUpdateRequest"];
export type SessionEndRequest = components["schemas"]["SessionEndRequest"];
export type SessionDeleteResponse = components["schemas"]["SessionDeleteResponse"];
export type SwitchSwimRequest = components["schemas"]["SwitchSwimRequest"];
export type SwimStintUpdateRequest = components["schemas"]["SwimStintUpdateRequest"];
export type StintDeleteResponse = components["schemas"]["StintDeleteResponse"];
export type CatchCreateRequest = components["schemas"]["CatchCreateRequest"];
export type CatchUpdateRequest = components["schemas"]["CatchUpdateRequest"];
export type CatchMutationResponse = components["schemas"]["CatchMutationResponse"];
export type CatchDeleteResponse = components["schemas"]["CatchDeleteResponse"];
export type PhotoUploadResponseDTO = components["schemas"]["PhotoUploadResponseDTO"];
export type OfflineActiveSessionDTO = components["schemas"]["OfflineActiveSessionDTO"];
export type OfflineContextSnapshotDTO = components["schemas"]["OfflineContextSnapshotDTO"];
export type OfflineContextResponseDTO = components["schemas"]["OfflineContextResponseDTO"];
export type OfflineSyncResponseDTO = components["schemas"]["OfflineSyncResponseDTO"];
export type OfflineSyncedEventDTO = components["schemas"]["OfflineSyncedEventDTO"];
export type OfflineFailedEventDTO = components["schemas"]["OfflineFailedEventDTO"];
export type DevToolsCapabilitiesDTO = components["schemas"]["DevToolsCapabilitiesDTO"];
export type DevToolsStatusDTO = components["schemas"]["DevToolsStatusDTO"];
export type EnvironmentSwitchRequest = components["schemas"]["EnvironmentSwitchRequest"];
export type EnvironmentSwitchResponseDTO =
  components["schemas"]["EnvironmentSwitchResponseDTO"];
export type SandboxActionResponseDTO = components["schemas"]["SandboxActionResponseDTO"];
export type BackfillReportDTO = components["schemas"]["BackfillReportDTO"];
export type AnomalyFlagDTO = components["schemas"]["AnomalyFlagDTO"];
export type AnomalyEditDTO = components["schemas"]["AnomalyEditDTO"];
export type FlaggedCatchMatchDTO = components["schemas"]["FlaggedCatchMatchDTO"];
export type TransferPreviewRequest = components["schemas"]["TransferPreviewRequest"];
export type TransferPreviewResponseDTO = components["schemas"]["TransferPreviewResponseDTO"];
export type TransferApplyAnomaliesRequest =
  components["schemas"]["TransferApplyAnomaliesRequest"];
export type TransferApplyAnomaliesResponseDTO =
  components["schemas"]["TransferApplyAnomaliesResponseDTO"];
export type TransferImportRequest = components["schemas"]["TransferImportRequest"];
export type ImportReportDTO = components["schemas"]["ImportReportDTO"];
export type LakeLocationDeleteResponseDTO =
  components["schemas"]["LakeLocationDeleteResponseDTO"];
export type EnvMode = EnvironmentSwitchRequest["mode"];
export type ImportMode = TransferPreviewResponseDTO["mode"];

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

/** Upload a catch photo via multipart/form-data to POST /api/photos. */
export async function uploadCatchPhotoFile(file: File): Promise<PhotoUploadResponseDTO> {
  const formData = new FormData();
  formData.append("file", file, file.name || "catch-photo.jpg");

  const targetUrl = resolvedBaseUrl ? `${resolvedBaseUrl}/api/photos` : "/api/photos";
  const response = await globalThis.fetch(targetUrl, {
    method: "POST",
    body: formData,
    credentials: "same-origin",
  });

  if (response.status === 401) {
    for (const listener of unauthorizedListeners) {
      listener();
    }
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok || !payload || typeof payload !== "object") {
    throw toApiError(response, payload);
  }
  return payload as PhotoUploadResponseDTO;
}

/**
 * Download a v2.1 JSON backup or pre-import safety snapshot via fetch so standalone iOS PWAs
 * never navigate away on error responses and preserve the server Content-Disposition filename.
 */
export async function downloadTransferExport(
  filters: ExportFilterValues = {},
): Promise<{ blob: Blob; filename: string }> {
  const params = buildExportQueryParams(filters);
  const query = params.toString();
  const path = query ? `/api/transfer/export?${query}` : "/api/transfer/export";
  const targetUrl = resolvedBaseUrl ? `${resolvedBaseUrl}${path}` : path;

  const response = await globalThis.fetch(targetUrl, {
    method: "GET",
    credentials: "same-origin",
  });

  if (response.status === 401) {
    for (const listener of unauthorizedListeners) {
      listener();
    }
  }

  if (!response.ok) {
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    throw toApiError(response, payload);
  }

  const filename = extractDownloadFilename(
    response.headers.get("content-disposition"),
    "carp_radar_backup.json",
  );
  const blob = await response.blob();
  return { blob, filename };
}
