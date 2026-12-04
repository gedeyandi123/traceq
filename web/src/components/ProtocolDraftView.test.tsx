// The Protocol Draft screen (Opsi A Compact Ordered Table + Slide-Over Drawer): Test Steps
// in sequential draft order, 1-click triage filters, Drawer with Prev/Next + useActionState +
// dirty-form guard, RunShellContext wiring, whole-document findings below, and clickable draft
// PDF citations.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { vi } from "vitest";

import messages from "../../messages/id.json";
import type { DecisionView } from "./Decisions";
import { counts, decision, RUN_ID } from "./decisions.fixture";
import { openBlockingModal, openDialogCount } from "./modal.fixture";
import {
  deviates,
  draftView,
  notReadStep,
  notTested,
  outdatedReference,
  outsideCapability,
  proposal,
  unitError,
} from "./protocolDraft.fixture";
import { ProtocolDraftView } from "./ProtocolDraftView";
import { RunShellProvider, useRunShell } from "./RunShellContext";

const action = async () => {};
const readOnly: DecisionView = { access: { mode: "readOnly", why: "noRole" } };

function DrawerObserver() {
  const { drawerOpen } = useRunShell();
  return <div data-testid="shell-drawer-open">{drawerOpen ? "open" : "closed"}</div>;
}

function renderDraft(view = draftView([]), decisions: DecisionView = readOnly) {
  return render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <RunShellProvider>
        <DrawerObserver />
        <ProtocolDraftView draft={view} runId={RUN_ID} decisions={decisions} />
      </RunShellProvider>
    </NextIntlClientProvider>,
  );
}

const imported = draftView([
  { finding: deviates, proposal: proposal({ id: 40, position: 0 }) },
  {
    finding: notTested,
    proposal: proposal({ id: 41, position: 1, state: "decided", decisions: [decision({ id: 9 })] }),
  },
]);

function stepRows() {
  const steps = within(screen.getByRole("region", { name: "Langkah uji" }));
  return steps.getAllByRole("row").slice(1);
}

test("lists every Test Step in draft order with clickable draft PDF citations and opens Drawer for full URS/comparators", async () => {
  const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(null, {
      status: 200,
      headers: { "content-type": "application/pdf" },
    }),
  );
  try {
    renderDraft(imported);

    expect(screen.getByText("OQ-TP201 rev 0, paket tinjauan TP-201-OQ-draft")).toBeDefined();
    expect(screen.getByText(/dirancang TraceQ sendiri tidak ditampilkan/)).toBeDefined();
    const rows = stepRows();
    expect(
      rows.map((r) => within(within(r).getByRole("rowheader")).getByRole("button").textContent),
    ).toEqual(["OQ-01", "OQ-02", "OQ-03"]);

    const first = within(rows[0]!);
    expect(first.getByText("minimal 100 kN")).toBeDefined();
    expect(first.getByText("URS-TP201-001")).toBeDefined();
    expect(first.getByText("≥ 100 kN")).toBeDefined();
    const acBtn = first.getByRole("button", { name: "OQ-TP201 rev 0, hlm. 1" });
    expect(acBtn.getAttribute("title")).toBe("OQ-01 Gaya kompresi minimal 100 kN");
    expect(first.getByText("Sesuai URS")).toBeDefined();
    expect(first.getByText("Tidak ada temuan")).toBeDefined();

    // Clicking the draft citation button opens the PDF modal at the cited page
    fireEvent.click(acBtn);
    const pdfIframe = await screen.findByTitle("OQ-TP201 rev 0, hlm. 1");
    expect(pdfIframe.getAttribute("src")).toContain(`/api/runs/${RUN_ID}/documents/OQ-TP201/0#page=1`);
    fireEvent.click(within(screen.getByRole("dialog", { name: /Sitasi:/ })).getByRole("button", { name: "Tutup dialog" }));

    // Open OQ-01 in Drawer and verify draft AC + URS + comparator citation buttons and RunShellContext wiring
    expect(screen.getByTestId("shell-drawer-open").textContent).toBe("closed");
    fireEvent.click(first.getByRole("button", { name: "OQ-01" }));
    expect(screen.getByTestId("shell-drawer-open").textContent).toBe("open");

    const dialog = await screen.findByRole("dialog", { name: "OQ-01" });
    const drawerDraftBtn = within(dialog).getByRole("button", { name: "OQ-TP201 rev 0, hlm. 1" });
    expect(drawerDraftBtn.getAttribute("title")).toBe("OQ-01 Gaya kompresi minimal 100 kN");
    const ursBtn = within(dialog).getByRole("button", { name: "URS-TP201 rev 1, hlm. 1" });
    expect(ursBtn.getAttribute("title")).toBe("Gaya kompresi minimal 100 kN.");
    expect(within(dialog).getByRole("button", { name: "FAT-TP201-M rev 0, hlm. 1" })).toBeDefined();

    // Clicking the draft citation inside the Drawer opens the PDF modal on page 1
    fireEvent.click(drawerDraftBtn);
    const drawerIframe = await screen.findByTitle("OQ-TP201 rev 0, hlm. 1");
    expect(drawerIframe.getAttribute("src")).toContain(`/api/runs/${RUN_ID}/documents/OQ-TP201/0#page=1`);
  } finally {
    fetchSpy.mockRestore();
  }
});

test("shows, per vendor document, deduplicated labels and compacts empty vendor docs onto one muted line", () => {
  renderDraft(imported);
  const [first, second] = stepRows();
  const docs = (row: HTMLElement) =>
    Array.from(row.querySelectorAll("[data-vendor-doc]")).map((el) => el.textContent);
  expect(docs(first!)).toEqual([
    expect.stringMatching(/^FAT-TP201-M: FAT-M-02: 102 kN/),
    "Datasheet DS-TP201",
    " · SAT-TP201",
  ]);
  expect(first!.textContent).not.toContain("FAT FAT-TP201-M");
  expect(first!.textContent).not.toContain("SAT SAT-TP201");
  expect(within(first!).getByText("Datasheet DS-TP201").closest("li")?.textContent).toBe(
    "Datasheet DS-TP201 · SAT-TP201: tidak ada",
  );
  expect(docs(second!)).toEqual(["Datasheet DS-TP201", " · FAT-TP201-M", " · SAT-TP201"]);
  expect(within(second!).getByText("Datasheet DS-TP201").closest("li")?.textContent).toBe(
    "Datasheet DS-TP201 · FAT-TP201-M · SAT-TP201: tidak ada",
  );
});

test("a Test Step whose reading was dropped is listed in draft order and filterable via Tidak terbaca", () => {
  const view = draftView([]);
  const [one, ...rest] = view.test_steps;
  renderDraft({ ...view, test_steps: [one!, notReadStep, ...rest] });

  const rows = stepRows();
  expect(
    rows.map((r) => within(within(r).getByRole("rowheader")).getByRole("button").textContent),
  ).toEqual(["OQ-01", "OQ-02A", "OQ-02", "OQ-03"]);
  const unread = within(rows[1]!);
  expect(
    unread.getByText(
      "Tidak terbaca: bacaannya dibuang oleh pemeriksaan kutipan (Gagal pemeriksaan kutipan)",
    ),
  ).toBeDefined();
  expect(unread.queryByText("Tidak ada temuan")).toBeNull();

  // 1-click triage filter chips
  expect(screen.getByRole("button", { name: /Semua\s*4/ })).toBeDefined();
  expect(screen.getByRole("button", { name: /Tidak terbaca\s*1/ })).toBeDefined();
  expect(screen.getByRole("button", { name: /Tidak dibandingkan\s*1/ })).toBeDefined();

  fireEvent.click(screen.getByRole("button", { name: /Tidak terbaca/ }));
  expect(stepRows().map((r) => within(r).getByRole("button").textContent)).toEqual(["OQ-02A"]);
});

test("a step that is not compared says so with the reason, and has no finding", () => {
  renderDraft(imported);
  const second = within(stepRows()[1]!);
  expect(second.getByText("Tidak dibandingkan: two-sided URS range")).toBeDefined();
  expect(second.queryByText("Menyimpang dari URS")).toBeNull();
});

test("a finding sits on its Test Step, and document-level findings sit below the steps", () => {
  renderDraft(imported);
  const third = within(stepRows()[2]!);
  expect(third.getByText("Menyimpang dari URS")).toBeDefined();
  expect(third.getByText("Kriteria penerimaan lebih longgar dari URS")).toBeDefined();
  expect(third.getByText("Belum diputuskan")).toBeDefined();

  const doc = within(screen.getByRole("region", { name: "Temuan tentang seluruh dokumen" }));
  expect(doc.getByText("Persyaratan tanpa langkah uji")).toBeDefined();
  expect(doc.getByText("URS-TP201-031")).toBeDefined();
  expect(doc.getByText(notTested.detail)).toBeDefined();
  expect(doc.getByText("Diterima oleh Ayu Kartika Sari, 16/11/2026 16.30 WIB")).toBeDefined();
  expect(doc.getByRole("button", { name: "OQ-TP201 rev 0, hlm. 8" }).getAttribute("title")).toBe(
    "URS-TP201-031 OQ-21",
  );

  // Document order: the steps come before the findings about the whole document.
  const steps = screen.getByRole("region", { name: "Langkah uji" });
  const whole = screen.getByRole("region", { name: "Temuan tentang seluruh dokumen" });
  expect(steps.compareDocumentPosition(whole) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("Drawer Prev/Next, useActionState accept/reject, and dirty-form guard work on draft findings", async () => {
  const inlineAction = vi.fn().mockResolvedValue({
    ok: false,
    error: "conflict",
    values: { decision: "rejected", reason: "Periksa ulang" },
  });
  renderDraft(imported, {
    counts: { ...counts, draft: { ...counts.draft, total: 2, undecided: 1, accepted: 1 } },
    access: { mode: "decide", action, inlineAction },
  });

  fireEvent.click(screen.getByRole("button", { name: "OQ-03" }));
  const dialog = await screen.findByRole("dialog", { name: "OQ-03" });
  expect(
    within(dialog).getByText(
      "OQ-03 menerima ≤ 65 dB(A), yang ditolak oleh URS-TP201-020: persyaratannya adalah ≤ 60 dB(A).",
    ),
  ).toBeDefined();

  const accept = within(dialog).getByRole("button", { name: "Terima" }).closest("form")!;
  expect(within(accept).queryByRole("textbox")).toBeNull();
  expect(accept.querySelector('input[name="screen"]')?.getAttribute("value")).toBe("draft");
  expect(accept.querySelector('input[name="proposal_id"]')?.getAttribute("value")).toBe("40");

  fireEvent.click(within(dialog).getByRole("button", { name: "Tolak…" }));
  const reasonBox = within(dialog).getByRole("textbox", {
    name: "Alasan perubahan",
  }) as HTMLTextAreaElement;
  expect(reasonBox.hasAttribute("required")).toBe(true);
  fireEvent.change(reasonBox, { target: { value: "Periksa ulang" } });
  fireEvent.submit(reasonBox.closest("form")!);

  await waitFor(() => {
    expect(within(dialog).getByRole("alert")).toBeDefined();
  });
  expect(
    (within(dialog).getByRole("textbox", { name: "Alasan perubahan" }) as HTMLTextAreaElement)
      .value,
  ).toBe("Periksa ulang");

  // Dirty-form guard blocks Prev navigation until discarded
  fireEvent.click(within(dialog).getByRole("button", { name: "Sebelumnya" }));
  expect(
    within(dialog).getByRole("alertdialog", {
      name: "Anda memiliki perubahan yang belum disimpan. Buang perubahan?",
    }),
  ).toBeDefined();
  fireEvent.click(within(dialog).getByRole("button", { name: "Buang perubahan" }));
  expect(await screen.findByRole("dialog", { name: "OQ-02" })).toBeDefined();

  // Close drawer so background regions/counts are visible again
  fireEvent.click(within(screen.getByRole("dialog", { name: "OQ-02" })).getByRole("button", { name: "Tutup panel" }));

  // Decision counts
  expect(screen.getByText("1/2 usulan sudah diputuskan")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Jumlah keputusan" }));
  const tally = within(screen.getByRole("table", { name: "Jumlah keputusan" }));
  expect(tally.getByRole("row", { name: /Temuan draf protokol/ })).toBeDefined();
  expect(tally.queryByRole("row", { name: /Baris cakupan/ })).toBeNull();
});

test("a reader sees the decisions and no decision control", () => {
  renderDraft(imported);
  expect(screen.getByText("Diterima oleh Ayu Kartika Sari, 16/11/2026 16.30 WIB")).toBeDefined();
  expect(screen.queryByRole("button", { name: /Terima|Tolak/ })).toBeNull();
  expect(screen.queryByText("Tolak…")).toBeNull();
  expect(screen.getByText(/Hanya membaca: identitas ini tidak memiliki peran/)).toBeDefined();
});

test("a run not imported shows the findings without decision state", async () => {
  renderDraft(draftView([{ finding: deviates, proposal: null }]), {
    access: { mode: "readOnly", why: "notImported" },
  });
  const doc = within(screen.getByRole("region", { name: "Temuan tentang seluruh dokumen" }));
  expect(doc.getByText("Tidak ada temuan tentang seluruh dokumen")).toBeDefined();

  fireEvent.click(screen.getByRole("button", { name: "OQ-03" }));
  const dialog = await screen.findByRole("dialog", { name: "OQ-03" });
  expect(
    within(dialog).getByText(
      "OQ-03 menerima ≤ 65 dB(A), yang ditolak oleh URS-TP201-020: persyaratannya adalah ≤ 60 dB(A).",
    ),
  ).toBeDefined();
  expect(within(dialog).queryByText("Belum diputuskan")).toBeNull();
  const findingsSection = within(dialog).getByRole("heading", { name: "Temuan" }).closest("section")!;
  const findingDraftCite = within(findingsSection).getByRole("button", { name: "OQ-TP201 rev 0, hlm. 2" });
  expect(findingDraftCite.getAttribute("title")).toBe("OQ-03 Kebisingan maks. 65 dB(A)");
});

test("J/K shortcuts navigate steps and closing the Drawer restores focus to the step trigger", async () => {
  renderDraft(imported);
  fireEvent.keyDown(window, { key: "j" });
  const dialog = await screen.findByRole("dialog", { name: "OQ-01" });
  fireEvent.keyDown(window, { key: "j" });
  const secondDialog = await screen.findByRole("dialog", { name: "OQ-02" });
  fireEvent.click(within(secondDialog).getByRole("button", { name: "Tutup panel" }));
  await waitFor(() => {
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "OQ-02" }));
  });
  expect(dialog).toBeDefined();
});

test("J/K shortcuts do nothing while a modal dialog is open (#349)", () => {
  renderDraft(imported);
  const button = openBlockingModal();
  fireEvent.keyDown(button, { key: "j" });
  fireEvent.keyDown(button, { key: "k" });
  expect(openDialogCount()).toBe(1);
  expect(document.activeElement).toBe(button);
});

test("a finding of a type no practitioner has reviewed carries its label in the table and the Drawer", async () => {
  renderDraft(draftView([{ finding: outsideCapability, proposal: null }]), {
    access: { mode: "readOnly", why: "notImported" },
  });
  const row = within(stepRows()[2]!);
  expect(row.getByText("Kriteria penerimaan di luar kemampuan yang tercantum di datasheet")).toBeDefined();
  expect(row.getByText("Belum ditinjau praktisi")).toBeDefined();

  fireEvent.click(row.getByRole("button", { name: "OQ-03" }));
  const dialog = await screen.findByRole("dialog", { name: "OQ-03" });
  expect(within(dialog).getByText("Belum ditinjau praktisi")).toBeDefined();
  expect(within(dialog).getByText(outsideCapability.detail)).toBeDefined();
});

test("a unit error is named and labelled as not reviewed by a practitioner", () => {
  renderDraft(draftView([{ finding: unitError, proposal: null }]), {
    access: { mode: "readOnly", why: "notImported" },
  });
  const row = within(stepRows()[2]!);
  expect(row.getByText("Satuan kriteria penerimaan salah")).toBeDefined();
  expect(row.getByText("Belum ditinjau praktisi")).toBeDefined();
});

test("an outdated reference is named and labelled as not reviewed by a practitioner", () => {
  renderDraft(draftView([{ finding: outdatedReference, proposal: null }]), {
    access: { mode: "readOnly", why: "notImported" },
  });
  const row = within(stepRows()[2]!);
  expect(row.getByText("Acuan dokumen dengan revisi lebih lama dari revisi terkini")).toBeDefined();
  expect(row.getByText("Belum ditinjau praktisi")).toBeDefined();
});

test("a finding of a reviewed type carries no such label", () => {
  renderDraft(draftView([{ finding: deviates, proposal: null }]), {
    access: { mode: "readOnly", why: "notImported" },
  });
  expect(screen.queryByText("Belum ditinjau praktisi")).toBeNull();
});
