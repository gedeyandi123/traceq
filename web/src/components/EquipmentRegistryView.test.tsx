import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, test, vi } from "vitest";

import type { EquipmentSummary } from "@/api/client";
import messages from "../../messages/id.json";
import { EquipmentRegistryView } from "./EquipmentRegistryView";

const mockRefresh = vi.fn();
const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: mockRefresh, push: mockPush }),
}));

const items: EquipmentSummary[] = [
  {
    equipment: "TP-201",
    name: "Fluid Bed Dryer",
    category: "Granulation",
    vault_document_count: 3,
    has_urs: true,
    run_count: 2,
    latest_run: {
      run_id: "r7-tp201",
      created: "2026-11-10T08:05:00Z",
      equipment: "TP-201",
      model: "claude-opus-5-5",
      mode: "replay",
      pipeline_version: "1",
    },
    latest_round: {
      id: 2,
      round_number: 2,
      run_id: "r2-tp201",
      status: "ready_for_protocol",
      at: "2026-11-12T08:00:00Z",
    },
    latest_protocol: {
      id: 7,
      run_id: "r3-tp201",
      status: "approved",
      at: "2026-11-14T08:00:00Z",
    },
    latest_execution: {
      id: 12,
      protocol_id: 7,
      run_id: "r4-tp201",
      status: "completed",
      open_deviations: 1,
      at: "2026-11-16T08:00:00Z",
    },
    latest_qualification_report: {
      id: 9,
      execution_id: 12,
      run_id: "r5-tp201",
      revision_number: 1,
      technical_conclusion: "qualified_with_deviations",
      next_requalification_date: "2027-11-25",
      pdf_sha256: "a".repeat(64),
      at: "2026-11-17T08:00:00Z",
    },
  },
  {
    equipment: "AC-102",
    vault_document_count: 0,
    has_urs: false,
    run_count: 0,
    latest_run: null,
    latest_round: null,
    latest_protocol: null,
    latest_execution: null,
    latest_qualification_report: null,
  },
];

describe("EquipmentRegistryView", () => {
  beforeEach(() => {
    mockRefresh.mockReset();
    mockPush.mockReset();
    vi.restoreAllMocks();
  });

  test("renders Equipment Registry links using each nested summary run_id and requalification fallback", () => {
    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentRegistryView items={items} mayDecide={false} />
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("link", { name: /TP-201/ }).getAttribute("href")).toBe("/runs/r7-tp201");
    expect(screen.getByRole("link", { name: /AC-102/ }).getAttribute("href")).toBe(
      "/equipment/AC-102/documents",
    );
    expect(screen.getByRole("link", { name: /R2 · Siap protokol/ }).getAttribute("href")).toBe(
      "/runs/r2-tp201/rounds",
    );
    expect(screen.getByRole("link", { name: /Disetujui/ }).getAttribute("href")).toBe(
      "/runs/r3-tp201/protocol",
    );
    expect(screen.getByRole("link", { name: /Selesai.*1 deviasi terbuka/ }).getAttribute("href")).toBe(
      "/runs/r4-tp201/execution",
    );
    const devPill = screen.getByText("1 deviasi terbuka").closest("span.rounded-full")!;
    expect(devPill.className).toContain("bg-fail-soft");
    expect(devPill.querySelector("svg")).not.toBeNull();
    expect(
      screen.getByRole("link", { name: /Memenuhi Syarat dengan Deviasi.*Rev 1/ }).getAttribute("href"),
    ).toBe("/runs/r5-tp201/report");

    expect(screen.getByText("0 dokumen acuan")).toBeDefined();
    expect(screen.getByText("0 analisis")).toBeDefined();
    expect(screen.getByText("3 dokumen acuan")).toBeDefined();
    expect(screen.getByText("2027-11-25")).toBeDefined();
    expect(screen.getByText("Belum dijadwalkan")).toBeDefined();
    expect(screen.queryByRole("button", { name: /Daftarkan Equipment/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Ubah Info/ })).toBeNull();
  });

  test("allows qualification-decider to register new Equipment and edit existing Equipment", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => ({}),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentRegistryView items={items} mayDecide />
      </NextIntlClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: /Daftarkan Peralatan/ }));
    fireEvent.change(screen.getByLabelText(messages.equipment.fieldTag), {
      target: { value: "eq-501" },
    });
    fireEvent.change(screen.getByLabelText(messages.equipment.fieldName), {
      target: { value: "Autoclave Sterilizer" },
    });
    fireEvent.click(screen.getByRole("button", { name: messages.equipment.registerSubmit }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/equipment",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            tag: "EQ-501",
            name: "Autoclave Sterilizer",
            category: null,
            notes: null,
          }),
        }),
      );
      expect(mockRefresh).toHaveBeenCalled();
    });

    const editBtn = screen.getByRole("button", { name: `${messages.equipment.editInfo} TP-201` });
    fireEvent.click(editBtn);
    fireEvent.change(screen.getByLabelText(messages.equipment.fieldReason), {
      target: { value: "Perbarui nama peralatan" },
    });
    fireEvent.click(screen.getByRole("button", { name: messages.equipment.editSubmit }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/equipment/TP-201",
        expect.objectContaining({
          method: "PATCH",
        }),
      );
    });
  });

  test("empty registry shows demo preset quick-load when enabled and navigates to Vault", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({}),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentRegistryView
          items={[]}
          mayDecide
          demoPreset={{
            enabled: true,
            equipment: "SAMPLE-01",
            corpus_document_count: 10,
            draft_revisions: [0],
          }}
        />
      </NextIntlClientProvider>,
    );

    const presetBtn = screen.getByRole("button", {
      name: /Muat paket contoh sintetis \(SAMPLE-01\)/,
    });
    fireEvent.click(presetBtn);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith("/api/demo/presets/SAMPLE-01/load-vault", {
        method: "POST",
      });
      expect(mockPush).toHaveBeenCalledWith("/equipment/SAMPLE-01/documents");
    });
  });

  it("omits competing Unggah draf link on Registry and gives Ubah Info unique accessible labels", () => {
    const items: EquipmentSummary[] = [
      {
        equipment: "TP-201",
        name: "Tablet Press 201",
        category: null,
        notes: null,
        vault_document_count: 0,
        has_urs: true,
        run_count: 1,
        latest_run: null,
        latest_round: null,
        latest_protocol: null,
        latest_execution: null,
        latest_qualification_report: null,
      },
    ];

    const { unmount } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentRegistryView items={items} mayDecide={false} />
      </NextIntlClientProvider>,
    );
    expect(screen.queryByRole("link", { name: "Unggah draf" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Ubah Info/ })).toBeNull();
    unmount();

    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentRegistryView items={items} mayDecide />
      </NextIntlClientProvider>,
    );
    expect(screen.queryByRole("link", { name: "Unggah draf" })).toBeNull();
    expect(
      screen.getByText("0 dokumen acuan").getAttribute("title"),
    ).toBe(messages.equipment.vaultEmptyImportedTitle);
    expect(
      screen.getByRole("button", { name: `${messages.equipment.editInfo} TP-201` }),
    ).toBeDefined();
  });

  test("aligns header/body cell padding via DataTable and keeps tag regex matching apiProxy (UX-11)", () => {
    render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <EquipmentRegistryView items={items} mayDecide />
      </NextIntlClientProvider>,
    );

    const eqRowHeader = screen.getByRole("link", { name: /TP-201/ }).closest("th")!;
    expect(eqRowHeader.className).not.toContain("px-4");

    fireEvent.click(screen.getByRole("button", { name: /Daftarkan Peralatan/ }));
    const tagInput = screen.getByLabelText(messages.equipment.fieldTag) as HTMLInputElement;
    expect(tagInput.getAttribute("pattern")).toBe("[0-9A-Za-z][0-9A-Za-z_-]{0,63}");
  });
});
