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
    expect(screen.getByText("Budget limit reached")).toBeDefined();
    unmount();

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentVaultView initial={vaultWithJobs} mayDecide />
      </NextIntlClientProvider>,
    );
    expect(screen.getByRole("button", { name: messages.vault.cancelJob })).toBeDefined();
  });
});
