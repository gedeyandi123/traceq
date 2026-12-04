import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { vi } from "vitest";

import type { ExecutionView, QualificationReportView } from "@/api/client";
import type { Session } from "@/auth/session";
import messages from "../../messages/id.json";
import { QualificationReportWorkbench } from "./QualificationReportWorkbench";

function reportFixture(
  overrides: Partial<QualificationReportView> = {},
): QualificationReportView {
  return {
    execution_id: 12,
    protocol_id: 7,
    equipment: "TP-201",
    run_id: "r7 TP/201",
    execution_copy_hash: "b".repeat(64),
    completed_at: "2026-11-25T10:00:00Z",
    technical_conclusion: "qualified_with_deviations",
    counts: {
      iq_total: 1,
      iq_passed: 1,
      iq_failed: 0,
      oq_total: 2,
      oq_passed: 2,
      oq_failed: 0,
      unsplit_total: 0,
      unsplit_passed: 0,
      unsplit_failed: 0,
      vendor_reference_count: 1,
      total_rows: 4,
      total_deviations: 1,
    },
    approval_note:
      "Label dari backend: ekspor 1",
    latest_export: {
      id: 9,
      revision_number: 1,
      technical_conclusion: "qualified_with_deviations",
      conclusion_note: "Catatan QA",
      next_requalification_date: "2027-11-25",
      approval_note: "Label dari backend: ekspor 1",
      snapshot_hash: "c".repeat(64),
      pdf_sha256: "d".repeat(64),
      template_version: "1",
      typst_version: "0.13",
      subject: "demo-0002",
      issuer: "http://127.0.0.1:9000",
      name: "Dewi Lestari",
      at: "2026-11-25T11:00:00Z",
    },
    exports: [
      {
        id: 9,
        revision_number: 1,
        technical_conclusion: "qualified_with_deviations",
        conclusion_note: "Catatan QA",
        next_requalification_date: "2027-11-25",
        approval_note: "Label dari backend: ekspor 1",
        snapshot_hash: "c".repeat(64),
        pdf_sha256: "d".repeat(64),
        template_version: "1",
        typst_version: "0.13",
        subject: "demo-0002",
        issuer: "http://127.0.0.1:9000",
        name: "Dewi Lestari",
        at: "2026-11-25T11:00:00Z",
      },
    ],
    ...overrides,
  };
}

function executionFixture(): ExecutionView {
  return {
    id: 12,
    protocol_id: 7,
    equipment: "TP-201",
    run_id: "r7 TP/201",
    submission_event_id: 19,
    submission_hash: "a".repeat(64),
    status: "completed",
    events: [],
    rows: [
      {
        requirement: "URS-TP201-002",
        text: "Kecepatan turret dapat diatur 20–70 rpm.",
        source: { doc: "URS-TP201", rev: 0, page: 1, quote: "20–70 rpm" },
        kind: "test_step",
        evidence: [],
        test_step: {
          origin: "accepted_draft",
          description: "Verifikasi rentang kecepatan turret.",
          method: "Atur turret ke 20 dan 70 rpm.",
          instrument: "TACH-07",
          acceptance: { type: "range", min: 20, max: 70, unit: "rpm" },
          stage: "OQ",
          witness_required: true,
        },
        attempts: [
          {
            id: 1,
            at: "2026-11-25T08:00:00Z",
            attempt_number: 1,
            requirement: "URS-TP201-002",
            subject: "demo-0001",
            issuer: "http://127.0.0.1:9000",
            name: "Ayu",
            versions: [],
            latest: {
              id: 1,
              at: "2026-11-25T08:00:00Z",
              version: 1,
              outcome_kind: "value",
              not_performable_reason: null,
              value: { type: "number", value: 45 },
              observation: null,
              instruments: [],
              no_calibrated_instrument_reason: null,
              evidence: [],
              verdict: "pass",
              version_hash: "e".repeat(64),
              reason_for_change: null,
              subject: "demo-0001",
              issuer: "http://127.0.0.1:9000",
              name: "Ayu",
              witness_confirmations: [
                {
                  id: 1,
                  version_id: 1,
                  at: "2026-11-25T08:05:00Z",
                  subject: "demo-0003",
                  issuer: "http://127.0.0.1:9000",
                  name: "Citra",
                  version_hash: "e".repeat(64),
                  voided: false,
                  note: "Sesuai pembacaan takometer",
                },
              ],
            },
            retest_deviation_id: 4,
            retest_reason: "Uji ulang setelah kalibrasi",
          },
        ],
      },
    ],
    deviations: [
      {
        id: 4,
        deviation_number: 1,
        status: "closed",
        cause: "failed",
        attempt_id: 1,
        deviation_class: "minor",
        requirement: "URS-TP201-002",
        description: "Takometer belum terpasang ulang",
        subject: "demo-0001",
        issuer: "http://127.0.0.1:9000",
        name: "Ayu",
        at: "2026-11-25T07:50:00Z",
        events: [],
        investigations: [],
      },
    ],
    completion_blockers: {
      blocked: false,
      rows_without_result: { count: 0, requirements: [] },
      open_deviations: { count: 0, items: [] },
      unconfirmed_witness_rows: { count: 0, requirements: [] },
    },
    frozen_copy: null,
    copy_hash: "b".repeat(64),
  };
}

const approverSession: Session = {
  name: "Dewi Lestari",
  subject: "demo-0002",
  issuer: "http://127.0.0.1:9000",
  mayDecide: false,
  mayApprove: true,
  mayExecute: false,
  mayWitness: false,
};

const readerSession: Session = {
  name: "Citra",
  subject: "demo-0003",
  issuer: "http://127.0.0.1:9000",
  mayDecide: false,
  mayApprove: false,
  mayExecute: false,
  mayWitness: true,
};

test("renders conclusion, stage counts, ADR 0007 notice, retest lineage, exports, and approver form", () => {
  const approveAction = vi.fn(async () => ({ ok: true, submittedAt: Date.now() }));
  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={executionFixture()}
        session={approverSession}
        approveAction={approveAction}
      />
    </NextIntlClientProvider>,
  );

  expect(screen.getAllByText("Memenuhi Syarat dengan Deviasi").length).toBeGreaterThan(0);
  // Without an electronic_signature on latest_export, the pre-export signature status notice is shown.
  expect(screen.getByText("Status Tanda Tangan Elektronik")).toBeDefined();
  expect(screen.getByText(/dirancang untuk 21 CFR Part 11, CPOB Annex 7/)).toBeDefined();
  expect(screen.getByText("1 lulus · 0 gagal")).toBeDefined();
  expect(screen.getByText("2 lulus · 0 gagal")).toBeDefined();
  expect(screen.getByText("Percobaan #1 (Deviasi #1)")).toBeDefined();
  expect(screen.getByText("#1")).toBeDefined();
  expect(screen.getByText("Rev 1")).toBeDefined();

  const downloadLink = screen.getByRole("link", { name: "Unduh PDF" });
  expect(downloadLink.getAttribute("href")).toBe(
    "/api/executions/12/qualification-reports/9/pdf",
  );

  expect(screen.getByLabelText("Tanggal rekualifikasi berikutnya (opsional)")).toBeDefined();
  const submitBtn = screen.getByRole("button", { name: "Terbitkan Laporan Kualifikasi (PDF)" });
  fireEvent.click(submitBtn);
});

test("hides approver form for non-approver and hides requalification date when not_qualified", () => {
  const approveAction = vi.fn(async () => ({ ok: true }));
  const { unmount } = render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture({ exports: [], latest_export: null })}
        execution={null}
        session={readerSession}
        approveAction={approveAction}
      />
    </NextIntlClientProvider>,
  );

  expect(screen.queryByRole("button", { name: "Terbitkan Laporan Kualifikasi (PDF)" })).toBeNull();
  expect(
    screen.getByText("Hanya peran Penyetuju yang dapat menerbitkan Laporan Kualifikasi."),
  ).toBeDefined();
  // Before any export the backend label is the legacy unsigned status; the hedge sentence shows instead.
  expect(screen.getByText("Tanda tangan dirancang untuk 21 CFR Part 11, CPOB Annex 7, dan draf EU GMP Annex 11 (2025), belum divalidasi; mode demo memakai tanda tangan demo.")).toBeDefined();
  expect(screen.queryByText(/bukan Tanda Tangan Elektronik/)).toBeNull();
  unmount();

  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture({ technical_conclusion: "not_qualified" })}
        execution={null}
        session={approverSession}
        approveAction={approveAction}
      />
    </NextIntlClientProvider>,
  );

  expect(screen.queryByLabelText("Tanggal rekualifikasi berikutnya (opsional)")).toBeNull();
  expect(
    screen.getByText(
      "Kesimpulan Tidak Memenuhi Syarat — tanggal rekualifikasi berikutnya tidak dapat dijadwalkan.",
    ),
  ).toBeDefined();
});

test("restores conclusion_note and next_requalification_date from sessionStorage and auto-opens ElectronicSignatureDialog on OIDC reauth return", async () => {
  window.sessionStorage.setItem(
    "traceq:reauth:report:r7 TP/201",
    JSON.stringify({
      conclusion_note: "Catatan tersimpan sebelum reauth",
      next_requalification_date: "2027-12-01",
    }),
  );
  const authTime = Math.floor(Date.now() / 1000) - 5;

  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={null}
        session={approverSession}
        signingAuth={{
          oidcMode: true,
          reauthAuthTime: authTime,
          signer: { name: "Citra Approver", username: "citra" },
        }}
        initialReauthTarget="qualification_report"
        approveAction={vi.fn(async () => ({ ok: true }))}
      />
    </NextIntlClientProvider>,
  );

  await waitFor(() => {
    expect(
      (screen.getByLabelText(/Catatan kesimpulan/i) as HTMLTextAreaElement).value,
    ).toBe("Catatan tersimpan sebelum reauth");
    expect(
      (screen.getByLabelText("Tanggal rekualifikasi berikutnya (opsional)") as HTMLInputElement).value,
    ).toBe("2027-12-01");
    expect(window.sessionStorage.getItem("traceq:reauth:report:r7 TP/201")).toBeNull();
  });
  expect(screen.getByRole("dialog")).toBeDefined();
  expect(screen.getByText(/detik tersisa/i)).toBeDefined();
  expect(screen.getByTestId("signature-signer").textContent).toBe("Citra Approver(citra)");
});

test("starts with empty draft fields on SSR/initial render before post-mount sessionStorage restore (A3-H1)", async () => {
  const { renderToStaticMarkup } = await import("react-dom/server");
  window.sessionStorage.setItem(
    "traceq:reauth:report:r7 TP/201",
    JSON.stringify({
      conclusion_note: "Catatan SSR tidak boleh bocor",
      next_requalification_date: "2028-01-15",
    }),
  );

  const html = renderToStaticMarkup(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={null}
        session={approverSession}
        approveAction={vi.fn(async () => ({ ok: true }))}
      />
    </NextIntlClientProvider>,
  );

  expect(html).not.toContain("Catatan SSR tidak boleh bocor");
  expect(html).not.toContain("2028-01-15");
  expect(window.sessionStorage.getItem("traceq:reauth:report:r7 TP/201")).not.toBeNull();
});

test("pressing Enter in the requalification date field does not issue the report without the signature dialog", async () => {
  const approveAction = vi.fn(async () => ({ ok: true, submittedAt: Date.now() }));
  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={null}
        session={approverSession}
        approveAction={approveAction}
      />
    </NextIntlClientProvider>,
  );

  const date = screen.getByLabelText("Tanggal rekualifikasi berikutnya (opsional)");
  expect(date.closest("form")).toBeNull();
  const user = userEvent.setup();
  await user.type(date, "2027-12-01{Enter}");

  expect(approveAction).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("the signature dialog's own form carries the report fields, the typed note and the date", async () => {
  const approveAction = vi.fn(async () => ({ ok: true, submittedAt: Date.now() }));
  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={null}
        session={approverSession}
        approveAction={approveAction}
      />
    </NextIntlClientProvider>,
  );

  const user = userEvent.setup();
  await user.type(screen.getByLabelText(/Catatan kesimpulan/i), "Catatan QA");
  fireEvent.change(screen.getByLabelText("Tanggal rekualifikasi berikutnya (opsional)"), {
    target: { value: "2027-12-01" },
  });
  await user.click(screen.getByRole("button", { name: "Terbitkan Laporan Kualifikasi (PDF)" }));

  const dialog = screen.getByRole("dialog");
  await user.click(
    within(dialog).getByRole("button", { name: "Terbitkan Laporan Kualifikasi (PDF)" }),
  );

  expect(approveAction).toHaveBeenCalledTimes(1);
  const fd = (approveAction.mock.calls[0] as unknown as [unknown, FormData])[1];
  expect(Object.fromEntries(fd.entries())).toEqual({
    run_id: "r7 TP/201",
    execution_id: "12",
    expected_revision_number: "2",
    expected_execution_copy_hash: "b".repeat(64),
    conclusion_note: "Catatan QA",
    next_requalification_date: "2027-12-01",
  });
});

test("export history colIssuer avoids duplicating signer name when electronic_signature is present", () => {
  const base = reportFixture();
  const signedExport = {
    ...base.exports[0]!,
    electronic_signature: {
      id: 77,
      at: "2026-11-25T11:00:00Z",
      record_type: "qualification_report" as const,
      signature_meaning: "approved" as const,
      content_hash: "c".repeat(64),
      hash_scheme_version: 1,
      signer_name: "Dewi Lestari",
      signer_subject: "demo-0002",
      signer_issuer: "http://127.0.0.1:9000",
      auth_time: "2026-11-25T11:00:00Z",
      is_demo: true,
      verified: true,
      label: "Tanda tangan demo",
    },
  };
  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture({ exports: [signedExport], latest_export: signedExport })}
        execution={null}
        session={readerSession}
        approveAction={vi.fn(async () => ({ ok: true }))}
      />
    </NextIntlClientProvider>,
  );

  const row = screen.getByRole("row", { name: /Rev 1/ });
  expect(within(row).getAllByText("Dewi Lestari")).toHaveLength(1);
  expect(within(row).getByText("Hash cocok")).toBeDefined();
  expect(
    screen.getAllByText(/Tanda tangan demo — identitas demo tanpa autentikasi ulang/i).length,
  ).toBeGreaterThanOrEqual(1);
});

test("renders localized Indonesian error even when action returns English detail", async () => {
  const approveAction = vi.fn(async () => ({
    ok: false,
    error: "reauth_required" as const,
    detail: "Fresh authentication required within 60 seconds",
  }));
  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={null}
        session={approverSession}
        approveAction={approveAction}
      />
    </NextIntlClientProvider>,
  );

  const user = userEvent.setup();
  await user.type(screen.getByLabelText(/Catatan kesimpulan/i), "Catatan QA");
  await user.click(screen.getByRole("button", { name: "Terbitkan Laporan Kualifikasi (PDF)" }));
  const dialog = screen.getByRole("dialog");
  await user.click(
    within(dialog).getByRole("button", { name: "Terbitkan Laporan Kualifikasi (PDF)" }),
  );

  await waitFor(() => {
    expect(screen.queryByText("Fresh authentication required within 60 seconds")).toBeNull();
    expect(screen.getAllByText(/Autentikasi ulang diperlukan/i).length).toBeGreaterThanOrEqual(1);
  });
});

test("maps retest_deviation_id to deviation_number and prefers frozen_copy.rows over live execution.rows (DATA-03)", () => {
  const ex = executionFixture();
  const baseRow = ex.rows[0]!;
  const performer = {
    subject: "demo-0001",
    issuer: "http://127.0.0.1:9000",
    name: "Ayu",
  };
  const frozenVersion = {
    id: 1,
    version: 1,
    outcome_kind: "value" as const,
    not_performable_reason: null,
    value: { type: "number" as const, value: 45 },
    observation: null,
    instruments: [],
    no_calibrated_instrument_reason: null,
    evidence_references: [],
    verdict: "pass" as const,
    version_hash: "e".repeat(64),
    performer,
    recorded_at: "2026-11-25T08:00:00Z",
    reason_for_change: null,
    witness_confirmations: [],
  };
  ex.rows = [
    {
      ...baseRow,
      requirement: "URS-LIVE-999",
      text: "Baris live yang harus dikalahkan frozen_copy",
    },
  ];
  ex.frozen_copy = {
    execution_id: ex.id,
    protocol_id: ex.protocol_id,
    equipment: ex.equipment,
    run_id: ex.run_id,
    submission_event_id: ex.submission_event_id,
    submission_hash: ex.submission_hash,
    completed_event_id: 2,
    completed_at: "2026-11-25T10:00:00Z",
    completer: performer,
    rows: [
      {
        requirement: "URS-FROZEN-001",
        text: "Baris salinan beku",
        source: baseRow.source,
        kind: "test_step",
        evidence: [],
        test_step: baseRow.test_step,
        attempts: [
          {
            id: 1,
            attempt_number: 1,
            performer,
            recorded_at: "2026-11-25T08:00:00Z",
            versions: [frozenVersion],
          },
          {
            id: 2,
            attempt_number: 2,
            performer,
            recorded_at: "2026-11-25T08:30:00Z",
            versions: [frozenVersion],
            retest_deviation_id: 47,
          },
        ],
      },
    ],
    deviations: [
      {
        id: 47,
        deviation_number: 1,
        requirement: "URS-FROZEN-001",
        attempt_id: 1,
        cause: "failed",
        status: "closed",
        deviation_class: "minor",
        description: "Deviasi nomor 1 dengan PK 47",
        opener: performer,
        opened_at: "2026-11-25T08:10:00Z",
        events: [],
        investigations: [],
      },
    ],
  };

  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={ex}
        session={readerSession}
        approveAction={vi.fn(async () => ({ ok: true }))}
      />
    </NextIntlClientProvider>,
  );

  // frozen_copy.rows takes precedence over live execution.rows
  expect(screen.getAllByText("URS-FROZEN-001").length).toBeGreaterThanOrEqual(1);
  expect(screen.queryByText("URS-LIVE-999")).toBeNull();

  // retest link shows deviation_number (#1), not raw DB primary key (#47)
  expect(screen.getByText(/Percobaan #2 \(Deviasi #1\)/)).toBeDefined();
  expect(screen.queryByText(/Deviasi #47/)).toBeNull();
});

test("hybrid approver preview renders inline AC, final observed value, expandable instruments/investigation/CAPA, and moves totalSummary out of vendorRef card (DATA-06)", async () => {
  const ex = executionFixture();
  const stepAttempt = ex.rows[0]!.attempts[0]!;
  stepAttempt.latest!.instruments = [
    { identifier: "TACH-07", calibration_due_date: "2027-06-30" },
  ];
  stepAttempt.latest!.observation = "Turret stabil di 45 rpm tanpa getaran.";
  ex.deviations[0]!.investigations = [
    {
      id: 11,
      at: "2026-11-25T08:15:00Z",
      version: 1,
      deviation_class: "minor",
      investigation: "Sensor takometer sempat kendor saat pemindahan unit.",
      capa: "Tambahkan cek kekencangan sensor pada checklist pra-eksekusi.",
      reason_for_change: null,
      subject: "demo-0001",
      issuer: "http://127.0.0.1:9000",
      name: "Ayu",
    },
  ];

  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={ex}
        session={approverSession}
        approveAction={vi.fn(async () => ({ ok: true }))}
      />
    </NextIntlClientProvider>,
  );

  // totalSummary is in top summary header bar, NOT inside Referensi Vendor KPI card
  const vendorCard = screen.getByText("Referensi Vendor").closest("div")?.parentElement;
  expect(vendorCard?.textContent).not.toContain("4 total baris");
  expect(screen.getByText("4 total baris · 1 deviasi")).toBeDefined();

  // Test Steps table shows Acceptance Criteria and final Observed Value inline
  const stepsTable = screen.getByRole("table", { name: "Langkah Uji & Silsilah Uji Ulang" });
  expect(within(stepsTable).getByText("Kriteria penerimaan")).toBeDefined();
  expect(within(stepsTable).getByText("Nilai Teramati Akhir")).toBeDefined();
  expect(within(stepsTable).getByText("20–70 rpm")).toBeDefined();
  expect(within(stepsTable).getByText("45 rpm")).toBeDefined();

  // Instruments, observation, investigation, and CAPA are revealed when expanding the step detail
  expect(within(stepsTable).queryByText(/TACH-07/)).toBeNull();
  const user = userEvent.setup();
  const expandBtn = within(stepsTable).getByRole("button", { name: /Detail/i });
  await user.click(expandBtn);

  expect(within(stepsTable).getByText(/TACH-07/)).toBeDefined();
  expect(within(stepsTable).getByText(/2027-06-30/)).toBeDefined();
  expect(within(stepsTable).getByText(/Turret stabil di 45 rpm tanpa getaran/)).toBeDefined();
  expect(
    within(stepsTable).getByText(/Sensor takometer sempat kendor saat pemindahan unit/),
  ).toBeDefined();
  expect(
    within(stepsTable).getByText(/Tambahkan cek kekencangan sensor pada checklist pra-eksekusi/),
  ).toBeDefined();
});

test("places steps and deviations/witnessing above approver form, reconciles voluntary witness rows, deduplicates step-linked deviations, and keeps CopyHashButton single-line", async () => {
  const ex = executionFixture();
  ex.rows[0]!.test_step!.witness_required = false;
  ex.deviations[0]!.investigations = [
    {
      id: 11,
      at: "2026-11-25T08:15:00Z",
      version: 1,
      deviation_class: "minor",
      investigation: "Investigasi langkah terkait.",
      capa: "CAPA langkah terkait.",
      reason_for_change: null,
      subject: "demo-0001",
      issuer: "http://127.0.0.1:9000",
      name: "Ayu",
    },
  ];
  ex.deviations.push({
    id: 5,
    deviation_number: 2,
    status: "closed",
    cause: "manual",
    attempt_id: null,
    deviation_class: "minor",
    requirement: null,
    description: "Deviasi manual umum tanpa baris langkah",
    subject: "demo-0001",
    issuer: "http://127.0.0.1:9000",
    name: "Ayu",
    at: "2026-11-25T08:20:00Z",
    events: [],
    investigations: [
      {
        id: 12,
        at: "2026-11-25T08:25:00Z",
        version: 1,
        deviation_class: "minor",
        investigation: "Investigasi deviasi manual.",
        capa: "CAPA deviasi manual.",
        reason_for_change: null,
        subject: "demo-0001",
        issuer: "http://127.0.0.1:9000",
        name: "Ayu",
      },
    ],
  });

  render(
    <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
      <QualificationReportWorkbench
        runId="r7 TP/201"
        report={reportFixture()}
        execution={ex}
        session={approverSession}
        approveAction={vi.fn(async () => ({ ok: true }))}
      />
    </NextIntlClientProvider>,
  );

  // 1. Summary, Steps, and Deviations/Witnessing appear BEFORE Approver issue form
  const stepsHeading = screen.getByRole("heading", { name: "Langkah Uji & Silsilah Uji Ulang" });
  const deviationsHeading = screen.getByRole("heading", { name: "Ringkasan Deviasi" });
  const issueHeading = screen.getByRole("heading", { name: "Terbitkan Laporan Kualifikasi (PDF)" });
  expect(
    stepsHeading.compareDocumentPosition(issueHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    deviationsHeading.compareDocumentPosition(issueHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();

  // 2. Voluntary witness confirmation on witness_required=false row is surfaced in Ringkasan Saksi
  const witnessSection = screen
    .getByRole("heading", { name: "Ringkasan Saksi" })
    .closest("section")!;
  expect(within(witnessSection).getByText("Konfirmasi opsional")).toBeDefined();
  expect(within(witnessSection).getByText(/Citra/)).toBeDefined();

  // 3. Step-linked deviation does not duplicate Investigation/CAPA in Ringkasan Deviasi; jump button opens step detail
  const deviationsSection = deviationsHeading.closest("section")!;
  expect(within(deviationsSection).queryByText("Investigasi langkah terkait.")).toBeNull();
  expect(within(deviationsSection).getByText("Investigasi deviasi manual.")).toBeDefined();

  const user = userEvent.setup();
  await user.click(within(deviationsSection).getByRole("button", { name: "Lihat detail" }));
  const stepsTable = screen.getByRole("table", { name: "Langkah Uji & Silsilah Uji Ulang" });
  expect(within(stepsTable).getByText("Investigasi langkah terkait.")).toBeDefined();

  // 4. Export history HASH VERIFIKASI CopyHashButton stays single-line
  const exportsTable = screen.getByRole("row", { name: /Rev 1/ }).closest("table")!;
  const copyButtons = within(exportsTable).getAllByRole("button", { name: "Salin hash" });
  for (const btn of copyButtons) {
    expect(btn.className).toContain("whitespace-nowrap");
  }
});
