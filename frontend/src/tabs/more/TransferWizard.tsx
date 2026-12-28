import { useEffect, useId, useMemo, useRef, useState, type ChangeEvent } from "react";
import {
  apiClient,
  downloadTransferExport,
  toApiError,
  type AnomalyFlagDTO,
  type ImportMode,
  type ImportReportDTO,
  type TransferPreviewResponseDTO,
} from "../../api/client";
import { Combobox } from "../../components/Combobox";
import { PixelIcon } from "../../components/icons/PixelIcons";
import { useApp } from "../../context/AppContext";
import { formatWeight } from "../../utils/formatting";
import {
  anomalyKey,
  buildAnomalyEditsPayload,
  isEditableAnomalyField,
  parseUploadedJsonBundle,
  resolveDeflaggedCatchRefs,
  validateExportDateRange,
} from "./moreUtils";

export interface TransferWizardProps {
  readonly knownLakes: readonly string[];
  readonly allSwims: readonly string[];
  readonly canImport: boolean;
  readonly isDemoMode: boolean;
  readonly environmentLabel: string;
  readonly isOffline: boolean;
  readonly onImported: () => Promise<void> | void;
}

type WizardStep = 1 | 2 | 3;

async function readFileAsText(file: File): Promise<string> {
  if (typeof file.text === "function") {
    return file.text();
  }
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error ?? new Error("Could not read file."));
    reader.readAsText(file);
  });
}

function triggerBrowserBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  try {
    anchor.click();
  } finally {
    anchor.remove();
    URL.revokeObjectURL(url);
  }
}

function buildDraftValuesFromAnomalies(
  anomalies: readonly AnomalyFlagDTO[],
): Record<string, string> {
  const drafts: Record<string, string> = {};
  for (const flag of anomalies) {
    drafts[anomalyKey(flag)] = flag.current_value;
  }
  return drafts;
}

/**
 * Real v2.0 / v2.1 JSON Export & 3-Step Import Wizard.
 *
 * Upholds Hard Invariant #4 strictly: duplicate detection uses the 4-field catch match key
 * (caught_at, weight_grams, carp_type, rod) with per-catch deflag toggles populating
 * `deflagged_catch_refs[]` — never field-name ignore toggles.
 */
export function TransferWizard({
  knownLakes,
  allSwims,
  canImport,
  isDemoMode,
  environmentLabel,
  isOffline,
  onImported,
}: TransferWizardProps) {
  const { weightUnit } = useApp();
  const fileInputId = useId();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const previewReqIdRef = useRef(0);

  // Export state
  const [exportLake, setExportLake] = useState<string>("All");
  const [exportFromDate, setExportFromDate] = useState<string>("");
  const [exportToDate, setExportToDate] = useState<string>("");
  const [isExporting, setIsExporting] = useState<boolean>(false);
  const [exportNotice, setExportNotice] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  // Import wizard state
  const [step, setStep] = useState<WizardStep>(1);
  const [importMode, setImportMode] = useState<ImportMode>("append");
  const [selectedFileName, setSelectedFileName] = useState<string>("");
  const [workingPayload, setWorkingPayload] = useState<Record<string, unknown> | null>(null);
  const [preview, setPreview] = useState<TransferPreviewResponseDTO | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [isPreviewing, setIsPreviewing] = useState<boolean>(false);
  const [isApplyingAnomalies, setIsApplyingAnomalies] = useState<boolean>(false);
  const [isDownloadingBackup, setIsDownloadingBackup] = useState<boolean>(false);
  const [backupDownloaded, setBackupDownloaded] = useState<boolean>(false);
  const [backupMessage, setBackupMessage] = useState<string | null>(null);
  const [skipBackupChecked, setSkipBackupChecked] = useState<boolean>(false);
  const [anomalyDrafts, setAnomalyDrafts] = useState<Record<string, string>>({});
  const [anomalyNotice, setAnomalyNotice] = useState<string | null>(null);
  const [skipSelections, setSkipSelections] = useState<Record<string, boolean>>({});
  const [replaceArmed, setReplaceArmed] = useState<boolean>(false);
  const [isImporting, setIsImporting] = useState<boolean>(false);
  const [importReport, setImportReport] = useState<ImportReportDTO | null>(null);

  // Reset export lake selector if the selected lake no longer exists after env switch
  useEffect(() => {
    if (exportLake !== "All" && !knownLakes.includes(exportLake)) {
      setExportLake("All");
    }
  }, [exportLake, knownLakes]);

  const deflaggedCatchRefs = useMemo(() => {
    if (!preview || importMode !== "append") {
      return [];
    }
    return resolveDeflaggedCatchRefs(preview.flagged_matches, skipSelections);
  }, [importMode, preview, skipSelections]);

  const pendingAnomalyEdits = useMemo(() => {
    if (!preview) {
      return [];
    }
    return buildAnomalyEditsPayload(preview.anomalies, anomalyDrafts);
  }, [anomalyDrafts, preview]);

  const backupAcknowledged =
    !preview?.needs_backup_prompt || backupDownloaded || skipBackupChecked;

  const skippedCount =
    preview && importMode === "append"
      ? Math.max(0, preview.flagged_matches.length - deflaggedCatchRefs.length)
      : 0;

  const resetWizardState = () => {
    previewReqIdRef.current += 1;
    setStep(1);
    setSelectedFileName("");
    setWorkingPayload(null);
    setPreview(null);
    setParseError(null);
    setImportError(null);
    setBackupDownloaded(false);
    setBackupMessage(null);
    setSkipBackupChecked(false);
    setAnomalyDrafts({});
    setAnomalyNotice(null);
    setSkipSelections({});
    setReplaceArmed(false);
    setImportReport(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  async function runPreview(
    payload: Record<string, unknown>,
    mode: ImportMode,
  ): Promise<void> {
    const reqId = ++previewReqIdRef.current;
    setIsPreviewing(true);
    setImportError(null);
    setAnomalyNotice(null);
    try {
      const { data, error, response } = await apiClient.POST("/api/transfer/preview", {
        body: { payload, mode },
      });
      if (reqId !== previewReqIdRef.current) {
        return;
      }
      if (error || !data) {
        throw toApiError(response, error);
      }
      setPreview(data);
      setAnomalyDrafts(buildDraftValuesFromAnomalies(data.anomalies));
      setSkipSelections({});
    } catch (err) {
      if (reqId !== previewReqIdRef.current) {
        return;
      }
      setPreview(null);
      setImportError(
        err instanceof Error ? err.message : "Failed to preview JSON import bundle.",
      );
    } finally {
      if (reqId === previewReqIdRef.current) {
        setIsPreviewing(false);
      }
    }
  }

  async function handleExportDownload() {
    if (isExporting || isOffline) {
      return;
    }
    const rangeError = validateExportDateRange(exportFromDate, exportToDate);
    if (rangeError) {
      setExportError(rangeError);
      setExportNotice(null);
      return;
    }
    setExportError(null);
    setExportNotice(null);
    setIsExporting(true);
    try {
      const { blob, filename } = await downloadTransferExport({
        lakeName: exportLake,
        fromDate: exportFromDate,
        toDate: exportToDate,
      });
      triggerBrowserBlobDownload(blob, filename);
      setExportNotice(`Downloaded ${filename}.`);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Failed to export JSON backup.");
    } finally {
      setIsExporting(false);
    }
  }

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    setImportReport(null);
    setParseError(null);
    setImportError(null);
    setPreview(null);
    setBackupDownloaded(false);
    setBackupMessage(null);
    setSkipBackupChecked(false);
    setReplaceArmed(false);
    setStep(1);
    setSelectedFileName(file.name);

    try {
      const rawText = await readFileAsText(file);
      const parsed = parseUploadedJsonBundle(rawText);
      if (!parsed.ok) {
        setWorkingPayload(null);
        setParseError(parsed.error);
        return;
      }
      setWorkingPayload(parsed.payload);
      await runPreview(parsed.payload, importMode);
    } catch {
      setWorkingPayload(null);
      setParseError("Could not read the selected JSON file. Please choose another file.");
    }
  }

  async function handleModeChange(nextMode: ImportMode) {
    if (nextMode === importMode) {
      return;
    }
    setImportMode(nextMode);
    setReplaceArmed(false);
    setImportError(null);
    if (workingPayload) {
      await runPreview(workingPayload, nextMode);
    }
  }

  async function handleDownloadPreImportBackup() {
    if (isDownloadingBackup || isOffline) {
      return;
    }
    setImportError(null);
    setIsDownloadingBackup(true);
    try {
      const { blob, filename } = await downloadTransferExport({ backup: true });
      triggerBrowserBlobDownload(blob, filename);
      setBackupDownloaded(true);
      setBackupMessage(`${environmentLabel} backup downloaded (${filename}).`);
    } catch (err) {
      setImportError(
        err instanceof Error ? err.message : "Failed to download pre-import backup.",
      );
    } finally {
      setIsDownloadingBackup(false);
    }
  }

  async function handleApplyAnomalyEdits() {
    if (!workingPayload || !preview || isApplyingAnomalies || isOffline) {
      return;
    }
    if (pendingAnomalyEdits.length === 0) {
      setAnomalyNotice("No field changes entered yet.");
      return;
    }
    setImportError(null);
    setAnomalyNotice(null);
    setIsApplyingAnomalies(true);
    try {
      const { data, error, response } = await apiClient.POST(
        "/api/transfer/apply-anomalies",
        {
          body: {
            payload: workingPayload,
            edits: pendingAnomalyEdits,
            mode: importMode,
          },
        },
      );
      if (error || !data) {
        throw toApiError(response, error);
      }
      setWorkingPayload(data.payload);
      setPreview(data.preview);
      setAnomalyDrafts(buildDraftValuesFromAnomalies(data.preview.anomalies));
      setSkipSelections({});
      setAnomalyNotice(
        data.preview.anomalies.length === 0
          ? "Edits applied — all anomalies resolved."
          : `Edits applied — ${data.preview.anomalies.length} anomaly warning(s) remaining.`,
      );
    } catch (err) {
      setImportError(
        err instanceof Error ? err.message : "Failed to apply anomaly edits.",
      );
    } finally {
      setIsApplyingAnomalies(false);
    }
  }

  async function handleExecuteImport() {
    if (!workingPayload || !preview?.is_valid || isImporting || isOffline) {
      return;
    }
    if (preview.needs_backup_prompt && !backupAcknowledged) {
      setImportError(
        "Download a pre-import backup or confirm you already have one in Step 1 first.",
      );
      return;
    }

    setImportError(null);
    setIsImporting(true);
    try {
      const { data, error, response } = await apiClient.POST("/api/transfer/import", {
        body: {
          payload: workingPayload,
          mode: importMode,
          deflagged_catch_refs: deflaggedCatchRefs,
          confirm_replace: importMode === "replace",
          backup_acknowledged: backupAcknowledged,
        },
      });
      if (error || !data) {
        throw toApiError(response, error);
      }
      setImportReport(data);
      setWorkingPayload(null);
      setPreview(null);
      setReplaceArmed(false);
      setBackupDownloaded(false);
      setSkipBackupChecked(false);
      setBackupMessage(null);
      await onImported();
    } catch (err) {
      setImportError(err instanceof Error ? err.message : "Import failed.");
    } finally {
      setIsImporting(false);
    }
  }

  const hasValidPreview = Boolean(preview?.is_valid);

  return (
    <div data-testid="transfer-wizard" className="flex flex-col gap-gutter-md">
      {/* SECTION A: Filtered v2.1 JSON Export (Unlocked in Demo Mode too) */}
      <div className="flex flex-col gap-gutter-sm">
        <div className="flex items-center justify-between gap-gutter-sm">
          <span className="font-label text-label-md text-on-surface">
            Export JSON Backup (v2.1)
          </span>
          {isDemoMode && (
            <span className="px-gutter-sm py-[2px] rounded-sm bg-surface-container border border-outline-variant font-label text-label-sm text-secondary">
              Available
            </span>
          )}
        </div>
        <p className="font-body text-label-sm text-on-surface-variant text-pretty">
          Download your sessions, swim stints, catches, baits/rigs, weather, and moon data as a
          portable backup file.
        </p>

        <label className="flex flex-col gap-gutter-xs">
          <span className="font-label text-label-sm text-on-surface-variant">Lake Filter</span>
          <select
            aria-label="Export lake filter"
            value={exportLake}
            onChange={(e) => {
              setExportLake(e.target.value);
              setExportNotice(null);
              setExportError(null);
            }}
            disabled={isOffline || isExporting}
            className="w-full min-h-touch-min rounded bg-surface-container border border-outline-variant px-gutter-md font-body text-body-md text-on-surface disabled:opacity-50"
          >
            <option value="All">All Lakes</option>
            {knownLakes.map((lake) => (
              <option key={lake} value={lake}>
                {lake}
              </option>
            ))}
          </select>
        </label>

        <div className="grid grid-cols-2 gap-gutter-sm">
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">From Date</span>
            <input
              type="date"
              aria-label="Export from date"
              value={exportFromDate}
              onChange={(e) => {
                setExportFromDate(e.target.value);
                setExportError(null);
                setExportNotice(null);
              }}
              disabled={isOffline || isExporting}
              className="w-full min-h-touch-min rounded bg-surface-container border border-outline-variant px-gutter-sm font-body text-body-md text-on-surface disabled:opacity-50"
            />
          </label>
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm text-on-surface-variant">To Date</span>
            <input
              type="date"
              aria-label="Export to date"
              value={exportToDate}
              onChange={(e) => {
                setExportToDate(e.target.value);
                setExportError(null);
                setExportNotice(null);
              }}
              disabled={isOffline || isExporting}
              className="w-full min-h-touch-min rounded bg-surface-container border border-outline-variant px-gutter-sm font-body text-body-md text-on-surface disabled:opacity-50"
            />
          </label>
        </div>

        {exportError && (
          <p
            role="alert"
            className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
          >
            {exportError}
          </p>
        )}

        {exportNotice && (
          <p
            role="status"
            className="rounded bg-surface-container-lowest border border-success px-gutter-md py-gutter-sm font-body text-label-sm text-success"
          >
            {exportNotice}
          </p>
        )}

        <button
          type="button"
          onClick={() => void handleExportDownload()}
          disabled={isOffline || isExporting}
          className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline text-on-surface font-label text-label-md uppercase flex items-center justify-center gap-gutter-sm active:scale-[0.98] disabled:opacity-50"
        >
          <PixelIcon name="ui-download" size={16} />
          <span>{isExporting ? "Preparing Export..." : "Download v2.1 JSON Bundle"}</span>
        </button>
      </div>

      {/* SECTION B: 3-Step Import Wizard */}
      <div className="border-t border-outline-variant pt-gutter-md flex flex-col gap-gutter-sm">
        <div className="flex items-center justify-between gap-gutter-sm">
          <span className="font-label text-label-md text-on-surface">Import Wizard</span>
          <span className="font-mono text-mono-md text-secondary tabular-nums">3 Steps</span>
        </div>

        {!canImport ? (
          <div
            data-testid="import-demo-locked"
            className="flex flex-col gap-gutter-sm"
          >
            <div className="rounded bg-secondary-container border border-secondary p-gutter-md flex items-start gap-gutter-sm">
              <PixelIcon name="ui-lock" size={18} className="mt-[2px]" />
              <div className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-md text-secondary uppercase">
                  Portfolio Demo — Showcase Locked
                </span>
                <p className="font-body text-label-sm text-on-surface text-pretty">
                  JSON import (inline anomaly editor, 4-field duplicate deflag, and pre-import
                  backup gate) is disabled in Demo Mode. Export above remains unlocked.
                </p>
              </div>
            </div>
            <input
              type="file"
              accept=".json,application/json"
              disabled
              aria-label="Upload JSON file (disabled in Demo Mode)"
              className="w-full min-h-touch-min rounded bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-sm font-body text-label-sm text-on-surface-variant opacity-50 cursor-not-allowed"
            />
            <button
              type="button"
              disabled
              className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface-variant font-label text-label-md uppercase opacity-50 cursor-not-allowed"
            >
              Run Import (Disabled in Demo)
            </button>
          </div>
        ) : isOffline ? (
          <div
            role="status"
            className="rounded bg-surface-container-lowest border border-offline p-gutter-md font-body text-label-sm text-offline"
          >
            Offline — reconnect to validate and import JSON backups.
          </div>
        ) : importReport ? (
          <div
            data-testid="import-complete-card"
            role="status"
            className="rounded bg-surface-container border border-success p-gutter-md flex flex-col gap-gutter-sm"
          >
            <div className="flex items-center gap-gutter-sm">
              <PixelIcon name="ui-check" size={18} />
              <span className="font-label text-label-md text-success uppercase">
                Import Complete ({importReport.environment_label} • {importReport.mode})
              </span>
            </div>
            <div className="grid grid-cols-2 gap-gutter-xs font-body text-label-sm text-on-surface">
              <span>
                Sessions:{" "}
                <strong className="font-mono text-mono-md text-primary tabular-nums">
                  +{importReport.sessions_inserted}
                </strong>{" "}
                ({importReport.sessions_reused} reused)
              </span>
              <span>
                Stints:{" "}
                <strong className="font-mono text-mono-md text-secondary tabular-nums">
                  +{importReport.stints_inserted}
                </strong>
              </span>
              <span>
                Catches:{" "}
                <strong className="font-mono text-mono-md text-primary tabular-nums">
                  +{importReport.catches_inserted}
                </strong>
              </span>
              <span>
                Skipped Dupes:{" "}
                <strong className="font-mono text-mono-md text-on-surface-variant tabular-nums">
                  {importReport.catches_skipped}
                </strong>
              </span>
              <span>
                Deflagged:{" "}
                <strong className="font-mono text-mono-md text-warning tabular-nums">
                  {importReport.deflagged_imported}
                </strong>
              </span>
              <span>
                Moon Computed:{" "}
                <strong className="font-mono text-mono-md text-tertiary tabular-nums">
                  {importReport.moon_backfilled_count}
                </strong>
              </span>
              {importReport.lake_locations_upserted > 0 && (
                <span className="col-span-2">
                  Lake Locations Upserted:{" "}
                  <strong className="font-mono text-mono-md text-secondary tabular-nums">
                    {importReport.lake_locations_upserted}
                  </strong>
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={resetWizardState}
              className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container-high border border-outline text-on-surface font-label text-label-md uppercase active:scale-[0.98]"
            >
              Import Another File
            </button>
          </div>
        ) : (
          <>
            {/* 3-Step Indicator Bar */}
            <div
              role="tablist"
              aria-label="Import wizard steps"
              className="grid grid-cols-3 gap-gutter-xs"
            >
              {(
                [
                  [1, "1. File & Backup"],
                  [2, "2. Review"],
                  [3, "3. Apply"],
                ] as const
              ).map(([stepNum, label]) => {
                const isSelected = step === stepNum;
                const canJump = stepNum === 1 || hasValidPreview;
                return (
                  <button
                    key={stepNum}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    disabled={!canJump}
                    onClick={() => setStep(stepNum)}
                    className={`min-h-touch-min px-gutter-xs rounded-sm font-label text-label-sm transition-colors duration-100 ${
                      isSelected
                        ? "bg-primary text-on-primary"
                        : "bg-surface-container border border-outline-variant text-on-surface-variant disabled:opacity-45"
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            {importError && (
              <p
                role="alert"
                className="rounded bg-surface-container-lowest border border-danger px-gutter-md py-gutter-sm font-body text-label-sm text-danger"
              >
                {importError}
              </p>
            )}

            {/* STEP 1: Upload, Mode, Preview & Pre-Import Backup Gate */}
            {step === 1 && (
              <div
                data-testid="import-step-1"
                className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm"
              >
                <div className="flex flex-col gap-gutter-xs">
                  <label
                    htmlFor={fileInputId}
                    className="font-label text-label-sm text-on-surface-variant"
                  >
                    Choose v2.0 / v2.1 JSON Bundle
                  </label>
                  <input
                    ref={fileInputRef}
                    id={fileInputId}
                    type="file"
                    accept=".json,application/json"
                    onChange={(e) => void handleFileChange(e)}
                    className="w-full min-h-touch-min rounded bg-surface-container-lowest border border-outline-variant px-gutter-sm py-gutter-sm font-body text-body-md text-on-surface file:mr-gutter-sm file:rounded-sm file:border-0 file:bg-secondary-container file:px-gutter-sm file:py-gutter-xs file:font-label file:text-label-sm file:text-secondary"
                  />
                  {selectedFileName && (
                    <span className="font-mono text-mono-md text-secondary truncate">
                      {selectedFileName}
                    </span>
                  )}
                </div>

                {/* Mode selector */}
                <div className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-sm text-on-surface-variant">
                    Import Mode
                  </span>
                  <div
                    role="group"
                    aria-label="Import mode"
                    className="grid grid-cols-2 gap-gutter-xs"
                  >
                    <button
                      type="button"
                      aria-pressed={importMode === "append"}
                      onClick={() => void handleModeChange("append")}
                      className={`min-h-touch-min px-gutter-xs rounded-sm font-label text-label-sm border ${
                        importMode === "append"
                          ? "bg-secondary-container border-secondary text-secondary"
                          : "bg-surface-container-lowest border-outline-variant text-on-surface-variant"
                      }`}
                    >
                      Append
                    </button>
                    <button
                      type="button"
                      aria-pressed={importMode === "replace"}
                      onClick={() => void handleModeChange("replace")}
                      className={`min-h-touch-min px-gutter-xs rounded-sm font-label text-label-sm border ${
                        importMode === "replace"
                          ? "bg-surface-container-lowest border-danger text-danger"
                          : "bg-surface-container-lowest border-outline-variant text-on-surface-variant"
                      }`}
                    >
                      Replace All
                    </button>
                  </div>
                </div>

                {isPreviewing && (
                  <p
                    role="status"
                    className="font-body text-label-sm text-secondary animate-pulse"
                  >
                    Validating JSON bundle...
                  </p>
                )}

                {/* Corrupt JSON or Schema Rejection Card */}
                {(parseError || (preview && !preview.is_valid)) && (
                  <div
                    data-testid="import-rejected-card"
                    role="alert"
                    className="rounded bg-surface-container-lowest border border-danger p-gutter-md flex flex-col gap-gutter-sm"
                  >
                    <div className="flex items-center justify-between gap-gutter-sm">
                      <span className="font-label text-label-md text-danger uppercase">
                        Import Rejected
                      </span>
                      {preview?.format_version && (
                        <span className="font-mono text-mono-md text-danger">
                          v{preview.format_version}
                        </span>
                      )}
                    </div>
                    {parseError && (
                      <p className="font-body text-label-sm text-on-surface">{parseError}</p>
                    )}
                    {preview?.errors && preview.errors.length > 0 && (
                      <ul className="list-disc pl-gutter-lg flex flex-col gap-gutter-xs font-body text-label-sm text-on-surface">
                        {preview.errors.map((err, idx) => (
                          <li key={idx}>{err}</li>
                        ))}
                      </ul>
                    )}
                    <button
                      type="button"
                      onClick={resetWizardState}
                      className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface font-label text-label-md uppercase"
                    >
                      Choose Another File
                    </button>
                  </div>
                )}

                {/* Valid Bundle Preview Counts & Backup Gate */}
                {preview?.is_valid && (
                  <div className="flex flex-col gap-gutter-sm pt-gutter-xs border-t border-outline-variant">
                    <div className="grid grid-cols-2 gap-gutter-xs">
                      <div className="rounded bg-surface-container-lowest border border-outline-variant p-gutter-sm flex flex-col">
                        <span className="font-label text-label-sm text-on-surface-variant">
                          Sessions
                        </span>
                        <span className="font-mono text-mono-lg text-primary tabular-nums">
                          {preview.session_count}
                        </span>
                      </div>
                      <div className="rounded bg-surface-container-lowest border border-outline-variant p-gutter-sm flex flex-col">
                        <span className="font-label text-label-sm text-on-surface-variant">
                          Catches
                        </span>
                        <span className="font-mono text-mono-lg text-primary tabular-nums">
                          {preview.catch_count}
                        </span>
                      </div>
                      <div className="rounded bg-surface-container-lowest border border-outline-variant p-gutter-sm flex flex-col">
                        <span className="font-label text-label-sm text-on-surface-variant">
                          Swim Stints
                        </span>
                        <span className="font-mono text-mono-md text-secondary tabular-nums">
                          {preview.stint_count}
                        </span>
                      </div>
                      <div className="rounded bg-surface-container-lowest border border-outline-variant p-gutter-sm flex flex-col">
                        <span className="font-label text-label-sm text-on-surface-variant">
                          Moon Backfilled
                        </span>
                        <span className="font-mono text-mono-md text-tertiary tabular-nums">
                          {preview.moon_backfilled_count}
                        </span>
                      </div>
                    </div>

                    {preview.lake_location_count > 0 && (
                      <p className="font-body text-label-sm text-secondary">
                        Includes {preview.lake_location_count} lake location
                        {preview.lake_location_count === 1 ? "" : "s"}.
                      </p>
                    )}

                    {/* Pre-Import Backup Safety Gate */}
                    {preview.needs_backup_prompt ? (
                      <div
                        data-testid="pre-import-backup-gate"
                        className="rounded bg-surface-container-lowest border border-warning p-gutter-md flex flex-col gap-gutter-sm"
                      >
                        <span className="font-label text-label-md text-warning uppercase">
                          Pre-Import Backup Recommended
                        </span>
                        <p className="font-body text-label-sm text-on-surface text-pretty">
                          Your {environmentLabel} database already contains data. Save a safety
                          snapshot before importing, or confirm you already have one.
                        </p>
                        <button
                          type="button"
                          onClick={() => void handleDownloadPreImportBackup()}
                          disabled={isDownloadingBackup}
                          className="w-full min-h-touch-min px-gutter-md rounded-sm bg-warning text-on-warning font-label text-label-md uppercase flex items-center justify-center gap-gutter-sm active:scale-[0.98] disabled:opacity-50"
                        >
                          <PixelIcon name="ui-download" size={16} />
                          <span>
                            {isDownloadingBackup
                              ? "Saving Backup..."
                              : "Download Pre-Import Backup"}
                          </span>
                        </button>
                        {backupMessage && (
                          <p
                            role="status"
                            className="font-body text-label-sm text-success"
                          >
                            {backupMessage}
                          </p>
                        )}
                        <label className="min-h-touch-min flex items-center gap-gutter-sm rounded bg-surface-container border border-outline-variant px-gutter-sm py-gutter-xs cursor-pointer">
                          <input
                            type="checkbox"
                            checked={skipBackupChecked}
                            onChange={(e) => setSkipBackupChecked(e.target.checked)}
                            className="w-5 h-5 accent-[#10F58A] shrink-0"
                          />
                          <span className="font-body text-label-sm text-on-surface">
                            I already have a backup — proceed without downloading
                          </span>
                        </label>
                      </div>
                    ) : (
                      <p
                        data-testid="backup-skipped-empty-db"
                        className="rounded bg-surface-container-lowest border border-success px-gutter-md py-gutter-sm font-body text-label-sm text-success"
                      >
                        Target database is empty — pre-import backup not required.
                      </p>
                    )}

                    <button
                      type="button"
                      onClick={() => setStep(2)}
                      className="w-full min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md uppercase active:scale-[0.98]"
                    >
                      Continue to Review
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* STEP 2: Inline Anomaly Editor & Per-Catch 4-Field Duplicate Deflag */}
            {step === 2 && preview?.is_valid && (
              <div
                data-testid="import-step-2"
                className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-md"
              >
                {/* Inline Anomaly Editor */}
                <div className="flex flex-col gap-gutter-sm">
                  <div className="flex items-center justify-between gap-gutter-sm">
                    <span className="font-label text-label-md text-warning">
                      Flagged Anomalies
                    </span>
                    <span className="font-mono text-mono-md text-on-surface-variant tabular-nums">
                      {preview.anomalies.length} found
                    </span>
                  </div>

                  {preview.anomalies.length === 0 ? (
                    <p className="rounded bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-sm font-body text-label-sm text-success">
                      No anomalies detected in this bundle.
                    </p>
                  ) : (
                    <div className="flex flex-col gap-gutter-sm">
                      {preview.anomalies.map((flag, idx) => {
                        const key = anomalyKey(flag);
                        const editable = isEditableAnomalyField(
                          flag.entity_type,
                          flag.field_name,
                        );
                        const draftValue = anomalyDrafts[key] ?? flag.current_value;

                        return (
                          <div
                            key={`${key}-${idx}`}
                            className="rounded bg-surface-container-lowest border border-warning/70 p-gutter-sm flex flex-col gap-gutter-xs"
                          >
                            <div className="flex items-center justify-between gap-gutter-xs flex-wrap">
                              <span className="font-label text-label-sm text-warning uppercase">
                                {flag.entity_type} • {flag.field_name}
                              </span>
                              <span className="font-mono text-mono-md text-on-surface-variant">
                                {flag.ref_id}
                              </span>
                            </div>
                            <p className="font-body text-label-sm text-on-surface text-pretty">
                              {flag.message}
                            </p>

                            {!editable ? (
                              <p
                                data-testid={`readonly-anomaly-${flag.field_name}`}
                                className="rounded bg-surface-container border border-outline-variant px-gutter-sm py-gutter-xs font-body text-label-sm text-on-surface-variant"
                              >
                                Read-only warning (fix `{flag.field_name}` in the source JSON
                                file if needed).
                              </p>
                            ) : flag.field_name === "swim_name" ? (
                              <Combobox
                                label={`Edit ${flag.ref_id} swim`}
                                value={draftValue}
                                onChange={(val) =>
                                  setAnomalyDrafts((prev) => ({ ...prev, [key]: val }))
                                }
                                options={allSwims}
                                placeholder="Enter swim name"
                                compact
                              />
                            ) : flag.field_name === "carp_type" ? (
                              <select
                                aria-label={`Edit ${flag.ref_id} carp_type`}
                                value={draftValue}
                                onChange={(e) =>
                                  setAnomalyDrafts((prev) => ({
                                    ...prev,
                                    [key]: e.target.value,
                                  }))
                                }
                                className="w-full min-h-touch-min rounded bg-surface-container border border-outline-variant px-gutter-md font-body text-body-md text-on-surface"
                              >
                                <option value="Mirror">Mirror</option>
                                <option value="Common">Common</option>
                              </select>
                            ) : flag.field_name === "rod" ? (
                              <select
                                aria-label={`Edit ${flag.ref_id} rod`}
                                value={draftValue}
                                onChange={(e) =>
                                  setAnomalyDrafts((prev) => ({
                                    ...prev,
                                    [key]: e.target.value,
                                  }))
                                }
                                className="w-full min-h-touch-min rounded bg-surface-container border border-outline-variant px-gutter-md font-body text-body-md text-on-surface"
                              >
                                <option value="Left">Left</option>
                                <option value="Middle">Middle</option>
                                <option value="Right">Right</option>
                              </select>
                            ) : (
                              <input
                                type="text"
                                aria-label={`Edit ${flag.ref_id} ${flag.field_name}`}
                                value={draftValue}
                                onChange={(e) =>
                                  setAnomalyDrafts((prev) => ({
                                    ...prev,
                                    [key]: e.target.value,
                                  }))
                                }
                                className="w-full min-h-touch-min rounded bg-surface-container border border-outline-variant px-gutter-md font-body text-body-md text-on-surface"
                              />
                            )}
                          </div>
                        );
                      })}

                      <button
                        type="button"
                        onClick={() => void handleApplyAnomalyEdits()}
                        disabled={isApplyingAnomalies}
                        className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container-high border border-outline text-secondary font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                      >
                        {isApplyingAnomalies
                          ? "Applying Edits..."
                          : "Apply Edits & Re-validate"}
                      </button>
                    </div>
                  )}

                  {anomalyNotice && (
                    <p
                      role="status"
                      className="rounded bg-surface-container-lowest border border-success px-gutter-md py-gutter-sm font-body text-label-sm text-success"
                    >
                      {anomalyNotice}
                    </p>
                  )}
                </div>

                {/* Per-Catch 4-Field Duplicate Deflag (Hard Invariant #4) */}
                <div className="border-t border-outline-variant pt-gutter-sm flex flex-col gap-gutter-sm">
                  <div className="flex items-center justify-between gap-gutter-sm">
                    <span className="font-label text-label-md text-on-surface">
                      Flagged Duplicate Catches
                    </span>
                    <span className="font-mono text-mono-md text-secondary tabular-nums">
                      {importMode === "append" ? `${preview.flagged_matches.length} flagged` : "Skipped"}
                    </span>
                  </div>

                  {importMode === "replace" ? (
                    <p className="font-body text-label-sm text-on-surface-variant">
                      Duplicate matching is skipped in Replace All mode because existing records
                      are cleared before importing.
                    </p>
                  ) : preview.flagged_matches.length === 0 ? (
                    <p className="rounded bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-sm font-body text-label-sm text-success">
                      No 4-field duplicate catches found.
                    </p>
                  ) : (
                    <>
                      <p className="font-body text-label-sm text-on-surface-variant text-pretty">
                        Matched strictly on the 4-field catch key (time, weight, species, rod).
                        Keep checked to skip duplicate, or uncheck to import that catch anyway.
                      </p>
                      <div className="flex flex-col gap-gutter-xs">
                        {preview.flagged_matches.map((match) => {
                          const keepSkipped = skipSelections[match.catch_ref] !== false;
                          const reasonLabel =
                            match.reason === "in_file"
                              ? "Duplicate in file"
                              : "Already in DB";
                          return (
                            <label
                              key={match.catch_ref}
                              data-testid={`flagged-match-${match.catch_ref}`}
                              className={`rounded border p-gutter-sm flex items-start gap-gutter-sm cursor-pointer ${
                                keepSkipped
                                  ? "bg-surface-container-lowest border-outline-variant"
                                  : "bg-secondary-container border-secondary"
                              }`}
                            >
                              <input
                                type="checkbox"
                                checked={keepSkipped}
                                onChange={(e) =>
                                  setSkipSelections((prev) => ({
                                    ...prev,
                                    [match.catch_ref]: e.target.checked,
                                  }))
                                }
                                aria-label={`Skip duplicate ${match.catch_ref}`}
                                className="w-5 h-5 mt-[2px] accent-[#10F58A] shrink-0"
                              />
                              <div className="flex-1 min-w-0 flex flex-col gap-[2px]">
                                <div className="flex items-center justify-between gap-gutter-xs">
                                  <span className="font-mono text-mono-md text-primary tabular-nums">
                                    {formatWeight(match.weight_grams, weightUnit, false)}
                                  </span>
                                  <span
                                    className={`px-gutter-xs py-[1px] rounded-sm font-label text-label-sm ${
                                      keepSkipped
                                        ? "bg-surface-container text-on-surface-variant"
                                        : "bg-warning text-on-warning"
                                    }`}
                                  >
                                    {keepSkipped ? "Skip duplicate" : "Import anyway"}
                                  </span>
                                </div>
                                <span className="font-label text-label-sm text-on-surface">
                                  {match.carp_type} • {match.rod} Rod
                                </span>
                                <span className="font-body text-label-sm text-on-surface-variant truncate">
                                  {match.lake_name}
                                  {match.swim_name ? ` / ${match.swim_name}` : ""} •{" "}
                                  {match.caught_at}
                                </span>
                                <span className="font-body text-label-sm text-secondary">
                                  {reasonLabel} • {match.catch_ref}
                                </span>
                              </div>
                            </label>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-gutter-sm pt-gutter-xs border-t border-outline-variant">
                  <button
                    type="button"
                    onClick={() => setStep(1)}
                    className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container-lowest border border-outline-variant text-on-surface font-label text-label-md uppercase"
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    onClick={() => setStep(3)}
                    className="min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md uppercase active:scale-[0.98]"
                  >
                    Next: Apply
                  </button>
                </div>
              </div>
            )}

            {/* STEP 3: Summary & Execute (Two-Step Confirm for Replace All) */}
            {step === 3 && preview?.is_valid && (
              <div
                data-testid="import-step-3"
                className="rounded bg-surface-container border border-outline-variant p-gutter-md flex flex-col gap-gutter-md"
              >
                <div className="flex flex-col gap-gutter-xs bg-surface-container-lowest border border-outline-variant rounded p-gutter-sm">
                  <div className="flex items-center justify-between">
                    <span className="font-label text-label-sm text-on-surface-variant">
                      Target Database
                    </span>
                    <span className="font-label text-label-sm text-primary uppercase">
                      {environmentLabel}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="font-label text-label-sm text-on-surface-variant">
                      Import Mode
                    </span>
                    <span
                      className={`font-label text-label-sm uppercase ${
                        importMode === "replace" ? "text-danger" : "text-secondary"
                      }`}
                    >
                      {importMode === "replace" ? "Replace All" : "Append"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="font-label text-label-sm text-on-surface-variant">
                      Bundle Contents
                    </span>
                    <span className="font-mono text-mono-md text-on-surface tabular-nums">
                      {preview.session_count} sessions • {preview.catch_count} catches
                    </span>
                  </div>
                  {importMode === "append" && preview.flagged_matches.length > 0 && (
                    <div className="flex items-center justify-between">
                      <span className="font-label text-label-sm text-on-surface-variant">
                        4-Field Duplicates
                      </span>
                      <span className="font-mono text-mono-md text-secondary tabular-nums">
                        {skippedCount} skip • {deflaggedCatchRefs.length} deflag
                      </span>
                    </div>
                  )}
                </div>

                {preview.anomalies.length > 0 && (
                  <p className="rounded bg-surface-container-lowest border border-warning px-gutter-md py-gutter-sm font-body text-label-sm text-warning">
                    {preview.anomalies.length} anomaly warning(s) remain from Step 2. You can
                    still import if intentional.
                  </p>
                )}

                {preview.needs_backup_prompt && !backupAcknowledged && (
                  <div
                    role="alert"
                    className="rounded bg-surface-container-lowest border border-warning p-gutter-sm flex flex-col gap-gutter-xs"
                  >
                    <p className="font-body text-label-sm text-warning">
                      Download a pre-import backup or acknowledge your existing backup in Step
                      1 before importing.
                    </p>
                    <button
                      type="button"
                      onClick={() => setStep(1)}
                      className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-warning text-warning font-label text-label-sm uppercase"
                    >
                      Go to Step 1
                    </button>
                  </div>
                )}

                {importMode === "append" ? (
                  <button
                    type="button"
                    disabled={isImporting || !backupAcknowledged}
                    onClick={() => void handleExecuteImport()}
                    className="w-full min-h-touch-min px-gutter-md rounded-sm bg-primary text-on-primary font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                  >
                    {isImporting ? "Importing..." : "APPEND NEW RECORDS"}
                  </button>
                ) : (
                  <div className="rounded bg-surface-container-lowest border border-danger p-gutter-md flex flex-col gap-gutter-sm">
                    <span className="font-label text-label-sm text-danger uppercase">
                      Destructive Override
                    </span>
                    <p className="font-body text-label-sm text-on-surface">
                      Replaces all existing {environmentLabel} sessions, swim stints, and
                      catches atomically with this bundle.
                    </p>
                    {replaceArmed ? (
                      <div className="grid grid-cols-2 gap-gutter-sm">
                        <button
                          type="button"
                          disabled={isImporting}
                          onClick={() => setReplaceArmed(false)}
                          className="min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-outline-variant text-on-surface font-label text-label-md uppercase"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          disabled={isImporting || !backupAcknowledged}
                          onClick={() => void handleExecuteImport()}
                          className="min-h-touch-min px-gutter-md rounded-sm bg-danger text-on-danger font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                        >
                          {isImporting ? "Replacing..." : "CONFIRM REPLACE ALL"}
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        disabled={isImporting || !backupAcknowledged}
                        onClick={() => setReplaceArmed(true)}
                        className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container border border-danger text-danger font-label text-label-md uppercase active:scale-[0.98] disabled:opacity-50"
                      >
                        REPLACE ALL DATA
                      </button>
                    )}
                  </div>
                )}

                <button
                  type="button"
                  disabled={isImporting}
                  onClick={() => setStep(2)}
                  className="w-full min-h-touch-min px-gutter-md rounded-sm bg-surface-container-lowest border border-outline-variant text-on-surface font-label text-label-md uppercase"
                >
                  Back to Review
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
