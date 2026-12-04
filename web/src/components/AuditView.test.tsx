import { readFileSync } from "node:fs";
import { join } from "node:path";

import { fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";

import type { AuditTrailPage } from "@/api/client";

import messages from "../../messages/id.json";
import { AuditView, type AuditViewState } from "./AuditView";

function renderAuditView(state: AuditViewState) {
  return render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <AuditView state={state} />
    </NextIntlClientProvider>,
  );
}

const samplePage: AuditTrailPage = {
  items: [
    {
      id: 42,
      at: "2026-11-16T09:30:00Z",
      actor: {
        subject: "demo-0001",
        issuer: "http://127.0.0.1:9000",
        name: "Ayu Kartika Sari",
      },
      action: "decision recorded",
      record_type: "proposal",
      record_id: "p-101",
      old_value: { class: "covered" },
      new_value: { class: "gap" },
      reason: "nilai di luar batas spesifikasi",
      chain_seq: 42,
      prev_hash: "a".repeat(64),
      entry_hash: "b".repeat(64),
      hash_scheme_version: 1,
    },
    {
      id: 41,
      at: "2026-11-16T08:00:00Z",
      actor: {
        subject: "demo-0002",
        issuer: "http://127.0.0.1:9000",
        name: "Dewi Anggraini Lestari",
      },
      action: "run imported",
      record_type: "run",
      record_id: "r-201",
      old_value: null,
      new_value: { proposals: 12 },
      reason: null,
      chain_seq: 41,
      prev_hash: "0".repeat(64),
      entry_hash: "a".repeat(64),
      hash_scheme_version: 1,
    },
  ],
  has_more: true,
  next_before_id: 41,
  chain_head: {
    chain_seq: 42,
    entry_id: 42,
    entry_at: "2026-11-16T09:30:00Z",
    entry_hash: "b".repeat(64),
    hash_scheme_version: 1,
  },
};

test("the table is a server component: only the detail island is a client component", () => {
  const read = (name: string) => readFileSync(join(__dirname, name), "utf-8");
  expect(read("AuditView.tsx")).not.toMatch(/^["']use client["']/m);
  expect(read("AuditDetail.tsx")).toMatch(/^["']use client["']/m);
});

test("renders localized signed-out alert with link to /signin", () => {
  renderAuditView({ kind: "unauthorized" });

  expect(screen.getByText(/Anda belum masuk/)).toBeDefined();
  const signInLink = screen.getByRole("link", {
    name: "Masuk (identitas demo)",
  });
  expect(signInLink.getAttribute("href")).toBe("/signin?next=/audit");
});

test("renders OIDC-neutral signed-out banner and link when oidcMode is true", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <AuditView state={{ kind: "unauthorized" }} oidcMode />
    </NextIntlClientProvider>,
  );

  const banner = screen.getByText(/Anda belum masuk/);
  expect(banner.textContent).not.toMatch(/persona demo|identitas demo/i);
  const signInLink = screen.getByRole("link", { name: "Masuk" });
  expect(signInLink.getAttribute("href")).toBe("/signin?next=/audit");
});

test("renders ADR 0007 info banner, filter form, rows with WIB timestamp, and opens JSON detail drawer", async () => {
  renderAuditView({
    kind: "ok",
    page: samplePage,
    filters: { actor: "Ayu", record_type: "proposal" },
  });

  // Honest info banner + Phase 3 hash-chain integrity bar
  expect(screen.getByText("Perlindungan append-only & rantai hash basis data")).toBeDefined();
  expect(
    screen.getByText(/trigger rantai hash SHA-256 aktif \(audit_trail_hash_chain\)/),
  ).toBeDefined();
  expect(screen.getByText("Integritas Rantai Hash (Postgres)")).toBeDefined();
  expect(screen.getByRole("button", { name: "Periksa integritas rantai hash" })).toBeDefined();

  // Filter bar preserves active values and hides mobile checkbox on >=sm viewports
  const form = screen.getByRole("form", { name: "Filter audit trail" });
  const toggleCheckbox = form.querySelector("#audit-filters-toggle");
  expect(toggleCheckbox?.className).toContain("sm:hidden");
  expect(form.getAttribute("method")).toBe("get");
  expect(form.getAttribute("action")).toBe("/audit");
  const actorInput = screen.getByLabelText("Pelaku (nama / subject)") as HTMLInputElement;
  expect(actorInput.value).toBe("Ayu");
  expect(screen.getByRole("button", { name: "Terapkan" })).toBeDefined();
  expect(screen.getByRole("link", { name: "Atur ulang filter" }).getAttribute("href")).toBe(
    "/audit",
  );

  // Rows render with WIB timestamp (2026-11-16T09:30:00Z -> 16/11/2026 16.30 WIB)
  const table = screen.getByRole("table");
  expect(within(table).getByText("16/11/2026 16.30 WIB")).toBeDefined();
  expect(screen.getByText("Ayu Kartika Sari")).toBeDefined();
  expect(screen.getByText("demo-0001")).toBeDefined();
  // Humanized Indonesian GMP labels with raw technical codes preserved in title
  const actionBadge = within(table).getByText("Keputusan dicatat");
  expect(actionBadge.getAttribute("title")).toBe("decision recorded");
  const recordTypeCell = within(table).getByText("Usulan");
  expect(recordTypeCell.getAttribute("title")).toBe("proposal");
  expect(screen.getByText("p-101")).toBeDefined();
  expect(screen.getByText("nilai di luar batas spesifikasi")).toBeDefined();

  // Curated FieldSelect dropdowns for Aksi & Jenis rekaman
  const actionSelect = screen.getByLabelText("Aksi") as HTMLSelectElement;
  expect(actionSelect.tagName).toBe("SELECT");
  const recordTypeSelect = screen.getByLabelText("Jenis rekaman") as HTMLSelectElement;
  expect(recordTypeSelect.tagName).toBe("SELECT");
  expect(recordTypeSelect.value).toBe("proposal");

  // Explicit header cell for Detail JSON column
  const headers = screen.getAllByRole("columnheader");
  expect(headers.some((th) => th.textContent?.includes("Detail"))).toBe(true);

  // Keyset pagination link preserves filters + before_id
  const olderLink = screen.getByRole("link", { name: "Muat lebih lama" });
  expect(olderLink.getAttribute("href")).toBe("/audit?actor=Ayu&record_type=proposal&before_id=41");

  // Open detail drawer for entry #42 (lazy-loaded only when opened)
  expect(screen.queryByRole("dialog")).toBeNull();
  const detailButtons = screen.getAllByRole("button", { name: "Detail JSON" });
  fireEvent.click(detailButtons[0]!);

  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Detail Entri Audit #42")).toBeDefined();
  expect(within(dialog).getByText("http://127.0.0.1:9000")).toBeDefined();
  expect(within(dialog).getByText("Keputusan dicatat")).toBeDefined();
  expect(within(dialog).getByText("decision recorded")).toBeDefined();
  expect(within(dialog).getByText("#42 · v1")).toBeDefined();
  expect(within(dialog).getByText("b".repeat(64))).toBeDefined();
  expect(within(dialog).getByText("a".repeat(64))).toBeDefined();
  expect(within(dialog).getAllByRole("button", { name: "Salin hash" }).length).toBeGreaterThanOrEqual(2);
  expect(within(dialog).getByText(/"class": "covered"/)).toBeDefined();
  expect(within(dialog).getByText(/"class": "gap"/)).toBeDefined();
});

test("localizes upload_job actions, humanizes PERUBAHAN summary, and keeps <pre> JSON raw in AuditDetailDrawer", async () => {
  renderAuditView({
    kind: "ok",
    page: {
      ...samplePage,
      items: [
        {
          ...samplePage.items[0]!,
          id: 44,
          action: "vault analysis succeeded",
          record_type: "upload_job",
          record_id: "88",
          old_value: { status: "running" },
          new_value: { status: "succeeded", equipment: "TP-201", job_kind: "vault_analysis" },
        },
        {
          ...samplePage.items[0]!,
          id: 45,
          action: "draft upload failed",
          record_type: "upload_job",
          record_id: "89",
          old_value: { status: "running" },
          new_value: { status: "failed" },
        },
      ],
    },
    filters: {},
  });

  const table = screen.getByRole("table");
  expect(within(table).getByText("Analisis Dokumen Acuan selesai").getAttribute("title")).toBe(
    "vault analysis succeeded",
  );
  expect(within(table).getByText("Unggahan draf gagal").getAttribute("title")).toBe(
    "draft upload failed",
  );
  expect(within(table).getAllByText("Pekerjaan Unggahan / Analisis")).toHaveLength(2);
  expect(
    within(table).getByText("status: Sedang berjalan → Selesai; peralatan: — → TP-201"),
  ).toBeDefined();

  const detailButtons = screen.getAllByRole("button", { name: "Detail JSON" });
  fireEvent.click(detailButtons[0]!);
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Analisis Dokumen Acuan selesai")).toBeDefined();
  expect(within(dialog).getByText("Pekerjaan Unggahan / Analisis ·")).toBeDefined();
  expect(within(dialog).getByText(/"job_kind": "vault_analysis"/)).toBeDefined();
});

test("localizes access review signed action and access_review record_type", () => {
  renderAuditView({
    kind: "ok",
    page: {
      ...samplePage,
      items: [
        {
          ...samplePage.items[0]!,
          id: 43,
          action: "access review signed",
          record_type: "access_review",
          record_id: "9",
        },
      ],
    },
    filters: {},
  });

  const table = screen.getByRole("table");
  expect(within(table).getByText("Tinjauan akses pengguna ditandatangani").getAttribute("title")).toBe(
    "access review signed",
  );
  expect(within(table).getByText("Tinjauan Akses Pengguna").getAttribute("title")).toBe(
    "access_review",
  );
});

test("renders back-to-newest pagination link when before_id is active and empty state when no items", () => {
  const { unmount } = renderAuditView({
    kind: "ok",
    page: {
      items: [samplePage.items[1]!],
      has_more: false,
      next_before_id: null,
      chain_head: samplePage.chain_head,
    },
    filters: { action: "run imported" },
    activeBeforeId: 42,
  });

  const backLink = screen.getByRole("link", {
    name: "Kembali ke halaman awal",
  });
  expect(backLink.getAttribute("href")).toBe("/audit?action=run+imported");
  expect(screen.queryByRole("link", { name: "Muat lebih lama" })).toBeNull();
  unmount();

  renderAuditView({
    kind: "ok",
    page: { items: [], has_more: false, next_before_id: null, chain_head: samplePage.chain_head },
    filters: {},
  });

  expect(screen.getByText("Tidak ada entri audit")).toBeDefined();
  expect(screen.getByText("Belum ada entri audit yang cocok dengan filter aktif.")).toBeDefined();
});
