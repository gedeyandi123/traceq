import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { VaultView } from "@/api/client";
import messages from "../../messages/id.json";
import { EquipmentVaultView } from "./EquipmentVaultView";

const mockRefresh = vi.fn();
const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: mockRefresh, push: mockPush }),
}));

function makeVault(overrides: Partial<VaultView> = {}): VaultView {
  return {
    equipment: "EQ-101",
    name: "Tablet Press",
    category: "Compression",
    notes: null,
    documents: [],
    has_urs: false,
    active_pages: 0,
    protocol_locked: false,
    replays_at_zero_usd: true,
    estimated_live_usd: 0,
    live_budget_usd: 5,
    live_remaining_usd: 5,
    max_pdf_bytes: 20 * 1024 * 1024,
    max_xlsx_bytes: 10 * 1024 * 1024,
    max_text_pages: 60,
    max_scan_pages: 20,
    max_run_pages: 150,
    ocr_available: true,
    cloud_notice: "Mode Cloud mengirim teks dokumen ke penyedia eksternal. Hanya data sintetis.",
    jobs: [],
    ...overrides,
  };
}

describe("EquipmentVaultView", () => {
  beforeEach(() => {
    mockRefresh.mockReset();
    mockPush.mockReset();
    vi.restoreAllMocks();
  });

  test("always renders ADR 0001 cloud notice and rejects .docx client-side", () => {
    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={makeVault()} mayDecide />
      </NextIntlClientProvider>,
    );

    expect(screen.getByText(messages.vault.cloudTitle)).toBeDefined();
    const input = screen.getByLabelText(messages.vault.fileLabel) as HTMLInputElement;
    const docxFile = new File(["word"], "URS-EQ101.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(input, { target: { files: [docxFile] } });

    expect(screen.getByRole("alert").textContent).toContain(messages.vault.problem.docxRejected);
  });

  test("uploads PDF with auto-suggested doc_id and rev, and disables Jalankan Analisis until URS exists", async () => {
    const updatedVault = makeVault({
      has_urs: true,
      active_pages: 4,
      documents: [
        {
          doc_id: "URS-EQ101",
          doc_type: "urs",
          language: "id",
          scope: "equipment",
          latest: {
            id: 1,
            equipment: "EQ-101",
            doc_id: "URS-EQ101",
            rev: 0,
            doc_type: "urs",
            format: "born_digital",
            language: "id",
            scope: "equipment",
            sha256: "b".repeat(64),
            size_bytes: 4096,
            pages: 4,
            at: "2026-11-30T08:00:00Z",
            uploaded_by: "Ayu Kartika Sari",
          },
          revisions: [],
        },
      ],
    });

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ status: 201, ok: true, json: async () => updatedVault.documents[0]!.latest })
      .mockResolvedValueOnce({ status: 200, ok: true, json: async () => updatedVault });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={makeVault()} mayDecide />
      </NextIntlClientProvider>,
    );

    const analyzeBtn = screen.getByRole("button", { name: messages.vault.runAnalysis });
    expect((analyzeBtn as HTMLButtonElement).disabled).toBe(true);

    const input = screen.getByLabelText(messages.vault.fileLabel) as HTMLInputElement;
    const pdfFile = new File(["%PDF-1.4"], "URS-EQ101.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [pdfFile] } });

    expect((screen.getByLabelText(messages.vault.docIdLabel) as HTMLInputElement).value).toBe(
      "URS-EQ101",
    );

    fireEvent.click(screen.getByRole("button", { name: messages.vault.uploadButton }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/api/equipment/EQ-101/vault/documents?"),
        expect.objectContaining({
          method: "POST",
          headers: { "content-type": "application/pdf" },
        }),
      );
      expect(screen.getByText("URS-EQ101")).toBeDefined();
    });

    expect(
      (screen.getByRole("button", { name: messages.vault.runAnalysis }) as HTMLButtonElement)
        .disabled,
    ).toBe(false);
  });

  test("renders queued cancel button, succeeded link, failed alert, and hides upload for read-only users", () => {
    const vaultWithJobs = makeVault({
      has_urs: true,
      replays_at_zero_usd: false,
      estimated_live_usd: 1.25,
      live_remaining_usd: 8.5,
      jobs: [
        {
          id: 10,
          equipment: "EQ-101",
          job_kind: "vault_analysis",
          rev: 0,
          sha256: "a".repeat(64),
          size_bytes: 100,
          pages: 4,
          status: "queued",
          reserved_usd: 1.25,
          cost_usd: null,
          run_id: null,
          message: null,
          at: "2026-11-30T08:00:00Z",
          started_at: null,
          finished_at: null,
          name: "Ayu",
        },
        {
          id: 11,
          equipment: "EQ-101",
          job_kind: "vault_analysis",
          rev: 0,
          sha256: "b".repeat(64),
          size_bytes: 100,
          pages: 4,
          status: "succeeded",
          reserved_usd: 0,
          cost_usd: 0,
          run_id: "run-eq101-1",
          message: null,
          at: "2026-11-30T07:50:00Z",
          started_at: "2026-11-30T07:50:01Z",
          finished_at: "2026-11-30T07:50:10Z",
          name: "Ayu",
        },
        {
          id: 12,
          equipment: "EQ-101",
          job_kind: "vault_analysis",
          rev: 0,
          sha256: "c".repeat(64),
          size_bytes: 100,
          pages: 4,
          status: "failed",
          reserved_usd: 0,
          cost_usd: 0,
          run_id: null,
          message: "Budget limit reached",
          at: "2026-11-30T07:40:00Z",
          started_at: null,
          finished_at: "2026-11-30T07:40:02Z",
          name: "Ayu",
        },
      ],
    });

    const { unmount } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={vaultWithJobs} mayDecide={false} />
      </NextIntlClientProvider>,
    );

    expect(screen.queryByLabelText(messages.vault.fileLabel)).toBeNull();
    expect(screen.queryByRole("button", { name: messages.vault.runAnalysis })).toBeNull();
    expect(screen.queryByRole("button", { name: messages.vault.cancelJob })).toBeNull();
    expect(
      screen.getByRole("link", { name: messages.vault.openMatrixAndFindings }).getAttribute("href"),
    ).toBe("/runs/run-eq101-1");
    expect(screen.getByText(messages.vault.jobFailedDetail)).toBeDefined();
    unmount();

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={vaultWithJobs} mayDecide />
      </NextIntlClientProvider>,
    );
    expect(screen.getByRole("button", { name: messages.vault.cancelJob })).toBeDefined();
  });

  test("renders Indonesian cloudNotice, keeps upload enabled when protocol_locked, and skips uploaded files on multi-file retry", async () => {
    const fetchMock = vi
      .fn()
      // 1st upload (A.pdf) -> 201
      .mockResolvedValueOnce({ ok: true, status: 201, json: async () => ({}) })
      // 2nd upload (B.pdf) -> 422
      .mockResolvedValueOnce({ ok: false, status: 422, json: async () => ({}) })
      // refreshVault after partial failure
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => makeVault() })
      // Retry: ONLY B.pdf should be uploaded -> 201
      .mockResolvedValueOnce({ ok: true, status: 201, json: async () => ({}) })
      // refreshVault after retry
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => makeVault() });
    vi.stubGlobal("fetch", fetchMock);

    const lockedVault = makeVault({
      protocol_locked: true,
      has_urs: true,
      cloud_notice: "English notice from API should not override Indonesian UI",
      jobs: [
        {
          id: 99,
          equipment: "EQ-101",
          job_kind: "vault_analysis",
          rev: 0,
          sha256: "d".repeat(64),
          size_bytes: 100,
          pages: 4,
          status: "running",
          reserved_usd: 0,
          cost_usd: null,
          run_id: null,
          message: null,
          at: "2026-11-30T08:00:00Z",
          started_at: "2026-11-30T08:00:01Z",
          finished_at: null,
          name: "Citra",
        },
      ],
    });

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={lockedVault} mayDecide />
      </NextIntlClientProvider>,
    );

    // Indonesian cloudNotice is shown instead of English vault.cloud_notice
    expect(screen.getByText(messages.vault.cloudNotice)).toBeDefined();
    expect(screen.queryByText("English notice from API should not override Indonesian UI")).toBeNull();

    // protocol_locked disables Jalankan Analisis, NOT document upload
    const analyzeBtn = screen.getByRole("button", { name: messages.vault.runAnalysis });
    expect((analyzeBtn as HTMLButtonElement).disabled).toBe(true);
    const fileInput = screen.getByLabelText(messages.vault.fileLabel) as HTMLInputElement;
    expect(fileInput.disabled).toBe(false);

    // Running job timer is not inside aria-live="polite"
    const tbodies = document.querySelectorAll("tbody[aria-live='polite']");
    expect(tbodies.length).toBe(0);

    // Multi-file upload: A.pdf succeeds, B.pdf fails, retry uploads ONLY B.pdf
    const fileA = new File(["a"], "A.pdf", { type: "application/pdf" });
    const fileB = new File(["b"], "B.pdf", { type: "application/pdf" });
    fireEvent.change(fileInput, { target: { files: [fileA, fileB] } });

    const submitBtn = screen.getByRole("button", { name: messages.vault.uploadButton });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(messages.vault.queueUploaded)).toBeDefined();
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);

    fireEvent.click(screen.getByRole("button", { name: messages.vault.uploadButton }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(5);
    });
    const postUrls = fetchMock.mock.calls
      .filter((c) => c[1]?.method === "POST")
      .map((c) => String(c[0]));
    expect(postUrls.length).toBe(3); // A, B, then only B on retry
    expect(postUrls[2]).toContain("doc_id=B");
  });

  test("shows corpus provenance Alert with 1-click link to Versi Dokumen when vault is empty and run_count > 0 (P1-1)", () => {
    const { unmount } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView
          initial={makeVault({ documents: [] })}
          mayDecide
          runCount={2}
          latestRunId="r7-tp201"
        />
      </NextIntlClientProvider>,
    );

    expect(screen.getByText(/Dokumen analisis berasal dari Impor Awal/i)).toBeDefined();
    const link = screen.getByRole("link", { name: /Versi Dokumen/i });
    expect(link.getAttribute("href")).toBe("/runs/r7-tp201/rounds?tab=documents");
    unmount();

    // Not shown when runCount is 0
    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={makeVault({ documents: [] })} mayDecide runCount={0} />
      </NextIntlClientProvider>,
    );
    expect(screen.queryByText(/Dokumen analisis berasal dari Impor Awal/i)).toBeNull();
  });

  test("keeps ADR 0001 notice always visible and pairs provenance + demo preset side-by-side when both active", () => {
    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView
          initial={makeVault({ documents: [] })}
          mayDecide
          runCount={1}
          latestRunId="r7-tp201"
          demoPreset={{
            enabled: true,
            equipment: "SAMPLE-01",
            corpus_document_count: 10,
            draft_revisions: [0],
          }}
        />
      </NextIntlClientProvider>,
    );

    expect(screen.getByText(messages.vault.cloudTitle)).toBeDefined();
    const provenanceTitle = screen.getByText(messages.vault.corpusProvenanceTitle);
    const demoTitle = screen.getByText(/Paket contoh sintetis tersedia/);
    const grid = provenanceTitle.closest(".grid");
    expect(grid).not.toBeNull();
    expect(grid?.contains(demoTitle)).toBe(true);
  });

  test("formats fractional and whole MiB vault upload limits cleanly", () => {
    const { unmount } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView
          initial={makeVault({
            max_pdf_bytes: Math.round(1.5 * 1024 * 1024),
            max_xlsx_bytes: 512 * 1024,
          })}
          mayDecide
        />
      </NextIntlClientProvider>,
    );
    expect(screen.getByText(/Maksimal 1,5 MB \(PDF\) \/ 0,5 MB \(XLSX\)/)).toBeDefined();
    unmount();

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView
          initial={makeVault({
            max_pdf_bytes: 25 * 1024 * 1024,
            max_xlsx_bytes: 10 * 1024 * 1024,
          })}
          mayDecide
        />
      </NextIntlClientProvider>,
    );
    expect(screen.getByText(/Maksimal 25 MB \(PDF\) \/ 10 MB \(XLSX\)/)).toBeDefined();
  });
});
