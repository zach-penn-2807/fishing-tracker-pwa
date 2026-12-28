import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppProvider } from "../../../context/AppContext";
import { TransferWizard } from "../TransferWizard";

function jsonResponse(body: unknown, status = 200, headers?: Record<string, string>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function makeBootstrap(isDemoMode = false) {
  return {
    public_demo_enabled: isDemoMode,
    require_owner_auth: false,
    is_locked: false,
    is_demo_mode: isDemoMode,
    is_test_mode: false,
    owner_unlock_configured: true,
    environment_label: isDemoMode ? "Demo" : "Live",
    status: { storage: "Local SQLite", media: "Local Disk", nlq: "Ready" },
    active_session: null,
    tackle: {
      lakes: ["Dovecote", "Pit 2"],
      swims_by_lake: { Dovecote: ["Motorway Swim"], "Pit 2": ["The Point", "Becks"] },
      baits: ["Krill Wafter"],
      rigs: ["Ronnie Rig"],
    },
    demo_nlq_remaining: isDemoMode ? 3 : null,
  };
}

function renderWizard(
  props: Partial<React.ComponentProps<typeof TransferWizard>> = {},
) {
  const onImported = props.onImported ?? vi.fn();
  return {
    onImported,
    ...render(
      <AppProvider>
        <TransferWizard
          knownLakes={["Dovecote", "Pit 2"]}
          allSwims={["Motorway Swim", "The Point", "Becks"]}
          canImport={true}
          isDemoMode={false}
          environmentLabel="Live"
          isOffline={false}
          onImported={onImported}
          {...props}
        />
      </AppProvider>,
    ),
  };
}

describe("TransferWizard", () => {
  const createObjectUrlMock = vi.fn(() => "blob:mock-download");
  const revokeObjectUrlMock = vi.fn();
  const anchorClickMock = vi.fn();

  beforeEach(() => {
    window.localStorage.clear();
    Object.defineProperty(window.navigator, "onLine", {
      value: true,
      configurable: true,
    });
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectUrlMock,
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectUrlMock,
      configurable: true,
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(anchorClickMock);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    createObjectUrlMock.mockClear();
    revokeObjectUrlMock.mockClear();
    anchorClickMock.mockClear();
  });

  it("shows Demo locked showcase while keeping Export unlocked with Lake/From/To validation", async () => {
    const user = userEvent.setup();
    const calledUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      calledUrls.push(url);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap(true));
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/transfer/export")) {
        return new Response('{"format_version":"2.1","sessions":[]}', {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "Content-Disposition": 'attachment; filename="fishing_demo_backup.json"',
          },
        });
      }
      return jsonResponse({}, 404);
    });

    renderWizard({ canImport: false, isDemoMode: true, environmentLabel: "Demo" });

    expect(screen.getByTestId("import-demo-locked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Run Import/i })).toBeDisabled();

    // From > To triggers inline validation without calling export
    await user.selectOptions(screen.getByLabelText("Export lake filter"), "Pit 2");
    await user.type(screen.getByLabelText("Export from date"), "2026-06-20");
    await user.type(screen.getByLabelText("Export to date"), "2026-06-10");
    await user.click(screen.getByRole("button", { name: /Download v2\.1 JSON Bundle/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "From date cannot be later than To date.",
    );

    // Fix date range and verify query params + filename download confirmation
    await user.clear(screen.getByLabelText("Export to date"));
    await user.type(screen.getByLabelText("Export to date"), "2026-06-30");
    await user.click(screen.getByRole("button", { name: /Download v2\.1 JSON Bundle/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Downloaded fishing_demo_backup.json.",
    );
    expect(
      calledUrls.some((u) =>
        u.includes("/api/transfer/export?lake_name=Pit+2&from_dt=2026-06-20&to_dt=2026-06-30"),
      ),
    ).toBe(true);
    expect(anchorClickMock).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlMock).toHaveBeenCalledTimes(1);
  });

  it("rejects malformed JSON client-side and schema-invalid bundles from preview", async () => {
    const user = userEvent.setup();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap(false));
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/transfer/preview")) {
        return jsonResponse({
          mode: "append",
          format_version: "9.9",
          source: "bad",
          is_valid: false,
          errors: ["Unsupported format_version '9.9'."],
          anomalies: [],
          flagged_matches: [],
          needs_backup_prompt: false,
          session_count: 0,
          stint_count: 0,
          catch_count: 0,
          lake_location_count: 0,
          moon_backfilled_count: 0,
        });
      }
      return jsonResponse({}, 404);
    });

    renderWizard();

    const fileInput = screen.getByLabelText(/Choose v2\.0 \/ v2\.1 JSON Bundle/i);
    await user.upload(
      fileInput,
      new File(["{not valid json"], "corrupt.json", { type: "application/json" }),
    );
    expect(await screen.findByTestId("import-rejected-card")).toHaveTextContent(
      "Malformed JSON file",
    );

    await user.click(screen.getByRole("button", { name: "Choose Another File" }));
    await user.upload(
      fileInput,
      new File(['{"format_version":"9.9","sessions":[]}'], "wrong_version.json", {
        type: "application/json",
      }),
    );
    expect(await screen.findByTestId("import-rejected-card")).toHaveTextContent(
      "Unsupported format_version '9.9'.",
    );
  });

  it("runs full 3-step Append round-trip with backup gate, anomaly edits, read-only flag, and per-catch deflag", async () => {
    const user = userEvent.setup();
    const onImported = vi.fn();
    let capturedApplyBody: Record<string, unknown> | null = null;
    let capturedImportBody: Record<string, unknown> | null = null;

    const sampleBundle = {
      format_version: "2.1",
      sessions: [
        {
          temp_session_id: "sess_001",
          lake_name: "Pit 2",
          start_time: "2026-06-01T08:00",
          swim_stints: [
            {
              temp_stint_id: "sess_001_stint_01",
              swim_name: "Unknown Swim",
              started_at: "2026-06-01T08:00",
              ended_at: "2026-06-01T18:00",
            },
          ],
          catches: [],
        },
      ],
    };

    const previewWithAnomalies = {
      mode: "append",
      format_version: "2.1",
      source: "upload",
      is_valid: true,
      errors: [],
      anomalies: [
        {
          level: "warning",
          entity_type: "stint",
          ref_id: "sess_001_stint_01",
          field_name: "swim_name",
          message: "swim_name is 'Unknown Swim'.",
          current_value: "Unknown Swim",
        },
        {
          level: "warning",
          entity_type: "catch",
          ref_id: "sess_001_catch_01",
          field_name: "temp_stint_id",
          message: "Unknown temp_stint_id.",
          current_value: "bad_stint",
        },
      ],
      flagged_matches: [
        {
          catch_ref: "sess_001_catch_01",
          temp_session_id: "sess_001",
          temp_stint_id: "sess_001_stint_01",
          match_key: ["2026-06-01T12:00", 14175, "Mirror", "Left"],
          reason: "existing_db",
          caught_at: "2026-06-01T12:00",
          carp_type: "Mirror",
          weight_grams: 14175,
          rod: "Left",
          lake_name: "Pit 2",
          swim_name: "The Point",
        },
        {
          catch_ref: "sess_001_catch_02",
          temp_session_id: "sess_001",
          temp_stint_id: "sess_001_stint_01",
          match_key: ["2026-06-01T14:00", 10206, "Common", "Right"],
          reason: "in_file",
          caught_at: "2026-06-01T14:00",
          carp_type: "Common",
          weight_grams: 10206,
          rod: "Right",
          lake_name: "Pit 2",
          swim_name: "Becks",
        },
      ],
      needs_backup_prompt: true,
      session_count: 1,
      stint_count: 1,
      catch_count: 2,
      lake_location_count: 1,
      moon_backfilled_count: 1,
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap(false));
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/transfer/preview")) {
        return jsonResponse(previewWithAnomalies);
      }
      if (url.includes("/api/transfer/export?backup=true")) {
        return new Response('{"format_version":"2.1","sessions":[]}', {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "Content-Disposition": 'attachment; filename="pre_import_live.json"',
          },
        });
      }
      if (url.includes("/api/transfer/apply-anomalies")) {
        const bodyText =
          typeof init?.body === "string"
            ? init.body
            : input instanceof Request
              ? await input.clone().text()
              : "{}";
        capturedApplyBody = JSON.parse(bodyText) as Record<string, unknown>;
        return jsonResponse({
          payload: { ...sampleBundle, edited: true },
          preview: {
            ...previewWithAnomalies,
            anomalies: [previewWithAnomalies.anomalies[1]!],
          },
        });
      }
      if (url.includes("/api/transfer/import")) {
        const bodyText =
          typeof init?.body === "string"
            ? init.body
            : input instanceof Request
              ? await input.clone().text()
              : "{}";
        capturedImportBody = JSON.parse(bodyText) as Record<string, unknown>;
        return jsonResponse({
          mode: "append",
          environment_label: "Live",
          sessions_inserted: 1,
          sessions_reused: 0,
          stints_inserted: 1,
          stints_reused: 0,
          catches_inserted: 1,
          catches_skipped: 1,
          deflagged_imported: 1,
          moon_backfilled_count: 1,
          lake_locations_upserted: 1,
        });
      }
      return jsonResponse({}, 404);
    });

    renderWizard({ onImported });

    // Upload valid bundle
    const fileInput = screen.getByLabelText(/Choose v2\.0 \/ v2\.1 JSON Bundle/i);
    await user.upload(
      fileInput,
      new File([JSON.stringify(sampleBundle)], "bundle.json", { type: "application/json" }),
    );

    // Pre-import backup gate appears and auto-satisfies on download
    expect(await screen.findByTestId("pre-import-backup-gate")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Download Pre-Import Backup" }));
    expect(await screen.findByText(/pre_import_live\.json/)).toBeInTheDocument();

    // Advance to Step 2 Review
    await user.click(screen.getByRole("button", { name: "Continue to Review" }));
    expect(screen.getByTestId("import-step-2")).toBeInTheDocument();

    // Non-editable temp_stint_id renders as read-only warning
    expect(screen.getByTestId("readonly-anomaly-temp_stint_id")).toBeInTheDocument();

    // Edit swim_name via Combobox and apply edits
    const swimInput = screen.getByLabelText("Edit sess_001_stint_01 swim");
    await user.clear(swimInput);
    await user.type(swimInput, "The Point");
    await user.click(screen.getByRole("button", { name: "Apply Edits & Re-validate" }));

    await waitFor(() => {
      expect(capturedApplyBody).toMatchObject({
        mode: "append",
        edits: [
          {
            entity_type: "stint",
            ref_id: "sess_001_stint_01",
            field_name: "swim_name",
            value: "The Point",
          },
        ],
      });
    });

    // Uncheck (deflag) first flagged catch only — keep second skipped
    expect(screen.getByTestId("flagged-match-sess_001_catch_01")).toHaveTextContent(
      "31 lb 4 oz",
    );
    await user.click(screen.getByLabelText("Skip duplicate sess_001_catch_01"));
    expect(screen.getByTestId("flagged-match-sess_001_catch_01")).toHaveTextContent(
      "Import anyway",
    );

    // Advance to Step 3 and execute Append
    await user.click(screen.getByRole("button", { name: "Next: Apply" }));
    expect(screen.getByTestId("import-step-3")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "APPEND NEW RECORDS" }));

    expect(await screen.findByTestId("import-complete-card")).toHaveTextContent(
      "Import Complete (Live • append)",
    );
    expect(capturedImportBody).toMatchObject({
      mode: "append",
      deflagged_catch_refs: ["sess_001_catch_01"],
      confirm_replace: false,
      backup_acknowledged: true,
    });
    expect(onImported).toHaveBeenCalledTimes(1);
  });

  it("skips backup prompt on empty DB and enforces 2-step confirmation for Replace All", async () => {
    const user = userEvent.setup();
    let capturedImportBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap(false));
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/transfer/preview")) {
        return jsonResponse({
          mode: "replace",
          format_version: "2.1",
          source: "upload",
          is_valid: true,
          errors: [],
          anomalies: [],
          flagged_matches: [],
          needs_backup_prompt: false,
          session_count: 2,
          stint_count: 2,
          catch_count: 5,
          lake_location_count: 0,
          moon_backfilled_count: 0,
        });
      }
      if (url.includes("/api/transfer/import")) {
        const bodyText =
          typeof init?.body === "string"
            ? init.body
            : input instanceof Request
              ? await input.clone().text()
              : "{}";
        capturedImportBody = JSON.parse(bodyText) as Record<string, unknown>;
        return jsonResponse({
          mode: "replace",
          environment_label: "Test",
          sessions_inserted: 2,
          sessions_reused: 0,
          stints_inserted: 2,
          stints_reused: 0,
          catches_inserted: 5,
          catches_skipped: 0,
          deflagged_imported: 0,
          moon_backfilled_count: 0,
          lake_locations_upserted: 0,
        });
      }
      return jsonResponse({}, 404);
    });

    renderWizard({ environmentLabel: "Test" });

    await user.click(screen.getByRole("button", { name: "Replace All" }));
    const fileInput = screen.getByLabelText(/Choose v2\.0 \/ v2\.1 JSON Bundle/i);
    await user.upload(
      fileInput,
      new File(['{"format_version":"2.1","sessions":[]}'], "replace.json", {
        type: "application/json",
      }),
    );

    expect(await screen.findByTestId("backup-skipped-empty-db")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Continue to Review" }));
    await user.click(screen.getByRole("button", { name: "Next: Apply" }));

    // Two-step confirmation for Replace All
    await user.click(screen.getByRole("button", { name: "REPLACE ALL DATA" }));
    expect(capturedImportBody).toBeNull();
    await user.click(screen.getByRole("button", { name: "CONFIRM REPLACE ALL" }));

    expect(await screen.findByTestId("import-complete-card")).toHaveTextContent(
      "Import Complete (Test • replace)",
    );
    expect(capturedImportBody).toMatchObject({
      mode: "replace",
      confirm_replace: true,
    });
  });

  it("allows manual 'I already have a backup' checkbox to satisfy the backup gate", async () => {
    const user = userEvent.setup();
    let capturedImportBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/bootstrap")) return jsonResponse(makeBootstrap(false));
      if (url.includes("/api/conditions/lakes")) return jsonResponse({ lakes: [] });
      if (url.includes("/api/transfer/preview")) {
        return jsonResponse({
          mode: "append",
          format_version: "2.1",
          source: "upload",
          is_valid: true,
          errors: [],
          anomalies: [],
          flagged_matches: [],
          needs_backup_prompt: true,
          session_count: 1,
          stint_count: 1,
          catch_count: 1,
          lake_location_count: 0,
          moon_backfilled_count: 0,
        });
      }
      if (url.includes("/api/transfer/import")) {
        const bodyText =
          typeof init?.body === "string"
            ? init.body
            : input instanceof Request
              ? await input.clone().text()
              : "{}";
        capturedImportBody = JSON.parse(bodyText) as Record<string, unknown>;
        return jsonResponse({
          mode: "append",
          environment_label: "Live",
          sessions_inserted: 1,
          sessions_reused: 0,
          stints_inserted: 1,
          stints_reused: 0,
          catches_inserted: 1,
          catches_skipped: 0,
          deflagged_imported: 0,
          moon_backfilled_count: 0,
          lake_locations_upserted: 0,
        });
      }
      return jsonResponse({}, 404);
    });

    renderWizard();
    const fileInput = screen.getByLabelText(/Choose v2\.0 \/ v2\.1 JSON Bundle/i);
    await user.upload(
      fileInput,
      new File(['{"format_version":"2.1","sessions":[]}'], "repeat.json", {
        type: "application/json",
      }),
    );

    expect(await screen.findByTestId("pre-import-backup-gate")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Continue to Review" }));
    await user.click(screen.getByRole("button", { name: "Next: Apply" }));

    // Import button disabled until backup downloaded or acknowledged
    expect(screen.getByRole("button", { name: "APPEND NEW RECORDS" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Go to Step 1" }));
    await user.click(
      screen.getByRole("checkbox", {
        name: /I already have a backup — proceed without downloading/i,
      }),
    );
    await user.click(screen.getByRole("button", { name: "Continue to Review" }));
    await user.click(screen.getByRole("button", { name: "Next: Apply" }));
    await user.click(screen.getByRole("button", { name: "APPEND NEW RECORDS" }));

    expect(await screen.findByTestId("import-complete-card")).toBeInTheDocument();
    expect(capturedImportBody).toMatchObject({ backup_acknowledged: true });
  });
});
