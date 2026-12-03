import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, test, vi } from "vitest";

import type {
  AuditTrailPage,
  DraftUploads,
  EquipmentSummary,
  ExecutionView,
  QualificationReportView,
  VaultView,
} from "@/api/client";
import HomeLayout from "@/app/(home)/layout";
import messages from "../../messages/id.json";
import { AuditView } from "./AuditView";
import { DraftUploadView } from "./DraftUploadView";
import { EquipmentRegistryView } from "./EquipmentRegistryView";
import { EquipmentVaultView } from "./EquipmentVaultView";
import { ExecutionViewPanel } from "./ExecutionView";
import { QualificationReportWorkbench } from "./QualificationReportWorkbench";
import { RUN_ID } from "./decisions.fixture";
import { approved, protocolView } from "./protocol.fixture";
import { PageHeader } from "./ui/ui";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
}));
vi.mock("@/components/SessionBar", () => ({
  SessionBar: () => <div data-testid="session-bar" />,
}));
vi.mock("next-intl/server", () => ({
  getTranslations: async (ns: string) => (key: string) =>
    (messages as unknown as Record<string, Record<string, string>>)[ns]?.[key] ?? `${ns}.${key}`,
}));

function headingLevels(container: HTMLElement): number[] {
  return Array.from(container.querySelectorAll("h1, h2, h3, h4, h5, h6")).map((el) =>
    Number(el.tagName.slice(1)),
  );
}

/**
 * Verifies strict sequential heading descent:
 * - starts with a single H1 (level 1),
 * - never skips a level when descending (e.g. H1->H3 or H2->H4 is forbidden),
 * - stepping back up any number of levels (e.g. H3->H2) is valid.
 */
function expectValidHeadingOrder(container: HTMLElement) {
  const levels = headingLevels(container);
  expect(levels.length).toBeGreaterThan(0);
  expect(levels[0]).toBe(1);
  expect(levels.filter((l) => l === 1)).toHaveLength(1);
  for (let i = 1; i < levels.length; i += 1) {
    const prev = levels[i - 1]!;
    const curr = levels[i]!;
    expect(curr, `Heading skipped from H${prev} to H${curr} in [${levels.join(",")}]`).toBeLessThanOrEqual(
      prev + 1,
    );
  }
}

const sampleVault: VaultView = {
  equipment: "TP-201",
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
  cloud_notice: "Mode Cloud",
  jobs: [],
};

const sampleDraftUploads: DraftUploads = {
  equipment: "TP-201",
  max_bytes: 10 * 1024 * 1024,
  max_pages: 40,
  live_budget_usd: 5,
  live_remaining_usd: 5,
  cloud_notice: "Mode Cloud",
  jobs: [],
  total: 0,
  truncated: false,
};

const sampleEquipment: EquipmentSummary[] = [
  {
    equipment: "TP-201",
    name: "Tablet Press",
    category: "Compression",
    vault_document_count: 2,
    has_urs: true,
    run_count: 1,
    latest_run: {
      run_id: "r1-tp201",
      created: "2026-11-10T08:05:00Z",
      equipment: "TP-201",
      model: "claude-opus-5-5",
      mode: "replay",
      pipeline_version: "1",
    },
    latest_round: null,
    latest_protocol: null,
    latest_execution: null,
    latest_qualification_report: null,
  },
];

const sampleAuditPage: AuditTrailPage = {
  items: [
    {
      id: 1,
      at: "2026-11-16T09:30:00Z",
      actor: { subject: "demo-0001", issuer: "http://127.0.0.1:9000", name: "Ayu" },
      action: "decision recorded",
      record_type: "proposal",
      record_id: "p-1",
      old_value: null,
      new_value: { class: "gap" },
      reason: null,
      chain_seq: 1,
      prev_hash: "0".repeat(64),
      entry_hash: "a".repeat(64),
      hash_scheme_version: 1,
    },
  ],
  has_more: false,
  next_before_id: null,
  chain_head: {
    chain_seq: 1,
    entry_id: 1,
    entry_at: "2026-11-16T09:30:00Z",
    entry_hash: "a".repeat(64),
    hash_scheme_version: 1,
  },
};

const sampleExecution: ExecutionView = {
  id: 12,
  protocol_id: 7,
  equipment: "TP-201",
  run_id: RUN_ID,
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
        witness_required: false,
      },
      attempts: [],
    },
  ],
  deviations: [],
  completion_blockers: {
    blocked: false,
    rows_without_result: { count: 0, requirements: [] },
    open_deviations: { count: 0, items: [] },
    unconfirmed_witness_rows: { count: 0, requirements: [] },
  },
  frozen_copy: null,
  copy_hash: "b".repeat(64),
};

const sampleReport: QualificationReportView = {
  execution_id: 12,
  protocol_id: 7,
  equipment: "TP-201",
  run_id: RUN_ID,
  execution_copy_hash: "b".repeat(64),
  completed_at: "2026-11-25T10:00:00Z",
  technical_conclusion: "qualified",
  counts: {
    iq_total: 1,
    iq_passed: 1,
    iq_failed: 0,
    oq_total: 1,
    oq_passed: 1,
    oq_failed: 0,
    unsplit_total: 0,
    unsplit_passed: 0,
    unsplit_failed: 0,
    vendor_reference_count: 0,
    total_rows: 2,
    total_deviations: 0,
  },
  approval_note: "Disetujui",
  latest_export: null,
  exports: [],
};

describe("A11y heading order (H1->H2->H3) & landmarks regression tests", () => {
  test("HomeLayout renders banner, navigation, and main landmarks", async () => {
    const ui = await HomeLayout({ children: <h1>Beranda</h1> });
    render(ui);

    expect(screen.getByRole("banner")).toBeTruthy();
    expect(screen.getByRole("navigation", { name: messages.homeNav.ariaLabel })).toBeTruthy();
    expect(screen.getByRole("main")).toBeTruthy();
  });

  test("EquipmentRegistryView maintains H1->H2 heading order", () => {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <main>
          <EquipmentRegistryView items={sampleEquipment} mayDecide />
        </main>
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("main")).toBeTruthy();
    expectValidHeadingOrder(container);
  });

  test("EquipmentVaultView maintains H1->H2 heading order and named section landmarks", () => {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <main>
          <PageHeader title={`${messages.vault.title} · TP-201`} lead={messages.vault.lead} size="home" />
          <EquipmentVaultView initial={sampleVault} mayDecide />
        </main>
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("main")).toBeTruthy();
    expect(screen.getByRole("region", { name: messages.vault.uploadHeading })).toBeTruthy();
    expect(screen.getByRole("region", { name: messages.vault.docsHeading })).toBeTruthy();
    expect(screen.getByRole("region", { name: messages.vault.analysisHeading })).toBeTruthy();
    expectValidHeadingOrder(container);
  });

  test("DraftUploadView maintains H1->H2 heading order", () => {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <main>
          <PageHeader title={`${messages.upload.title} · TP-201`} lead={messages.upload.lead} size="home" />
          <DraftUploadView initial={sampleDraftUploads} />
        </main>
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("main")).toBeTruthy();
    expectValidHeadingOrder(container);
  });

  test("AuditView maintains H1->H2 heading order", () => {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <main>
          <PageHeader title={messages.audit.title} lead={messages.audit.lead} size="home" />
          <AuditView state={{ kind: "ok", page: sampleAuditPage, filters: {} }} />
        </main>
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("main")).toBeTruthy();
    expectValidHeadingOrder(container);
  });

  test("ExecutionViewPanel maintains H1->H2->H3 heading order", () => {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <main>
          <PageHeader title={messages.execution.title} lead={messages.execution.intro} />
          <ExecutionViewPanel
            runId={RUN_ID}
            protocol={protocolView(approved)}
            execution={sampleExecution}
            startAction={async () => ({ ok: true })}
            recordAction={async () => ({ ok: true })}
          />
        </main>
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("main")).toBeTruthy();
    expectValidHeadingOrder(container);
  });

  test("QualificationReportWorkbench maintains H1->H2->H3 heading order", () => {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages} timeZone="UTC">
        <main>
          <PageHeader title={messages.report.title} lead={messages.report.intro} />
          <QualificationReportWorkbench
            runId={RUN_ID}
            execution={sampleExecution}
            report={sampleReport}
            session={{
              subject: "demo-0002",
              issuer: "http://127.0.0.1:9000",
              name: "Dewi Lestari",
              mayDecide: false,
              mayApprove: true,
              mayExecute: false,
              mayWitness: false,
            }}
            approveAction={async () => ({ ok: true, submittedAt: Date.now() })}
          />
        </main>
      </NextIntlClientProvider>,
    );

    expect(screen.getByRole("main")).toBeTruthy();
    expectValidHeadingOrder(container);
  });
});
