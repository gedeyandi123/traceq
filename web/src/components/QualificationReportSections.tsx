"use client";

import {
  Award,
  ChevronDown,
  ChevronRight,
  Download,
  GitBranch,
  Lock,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { Fragment } from "react";

import type { ExecutionView, QualificationReportView } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { formatValue } from "@/components/RequiredObservedUnit";
import { SignatureBadge } from "@/components/SignatureBadge";
import { CopyHashButton } from "@/components/ui/CopyHashButton";
import {
  DeviationStatusBadge,
  StageBadge,
  TechnicalConclusionBadge,
  VerdictBadge,
} from "@/components/ui/StatusBadge";
import { SubtleTag } from "@/components/ui/StatusPill";
import { Button, DataTable, EmptyState, SectionHeading } from "@/components/ui/ui";
import { WitnessBadge } from "@/components/ui/WitnessBadge";
import { formatAttemptValue } from "@/lib/formatAttemptValue";

export type ReportStepRow =
  | NonNullable<ExecutionView["frozen_copy"]>["rows"][number]
  | ExecutionView["rows"][number];

export type ReportAttemptVersion =
  | NonNullable<ExecutionView["frozen_copy"]>["rows"][number]["attempts"][number]["versions"][number]
  | NonNullable<ExecutionView["rows"][number]["attempts"][number]["latest"]>;

export type ReportDeviation =
  | NonNullable<ExecutionView["frozen_copy"]>["deviations"][number]
  | ExecutionView["deviations"][number];

type ReportT = ReturnType<typeof useTranslations<"report">>;
type ExecT = ReturnType<typeof useTranslations<"execution">>;
type MatrixT = ReturnType<typeof useTranslations<"matrix">>;
type WhenT = ReturnType<typeof useTranslations<"decisions">>;
type UiT = ReturnType<typeof useTranslations<"ui">>;

function getLatestAttemptVersion(row: ReportStepRow): ReportAttemptVersion | undefined {
  const lastAttempt = row.attempts.at(-1);
  if (!lastAttempt) return undefined;
  return ("latest" in lastAttempt ? lastAttempt.latest : lastAttempt.versions.at(-1)) ?? undefined;
}

function InvestigationCapaDetails({
  investigation,
  capa,
  t,
  className = "m-0 space-y-1 text-[11px]",
}: {
  investigation: string;
  capa: string | null;
  t: ReportT;
  className?: string;
}) {
  return (
    <dl className={className}>
      <div>
        <dt className="font-semibold text-ink-muted">{t("detailInvestigation")}</dt>
        <dd className="m-0 text-ink">{investigation}</dd>
      </div>
      <div>
        <dt className="font-semibold text-ink-muted">{t("detailCapa")}</dt>
        <dd className="m-0 text-ink">{capa ?? t("detailNoCapa")}</dd>
      </div>
    </dl>
  );
}

/** Technical conclusion & frozen execution stage counts card. */
export function ReportSummaryCard({
  report,
  t,
  when,
  ui,
}: {
  report: QualificationReportView;
  t: ReportT;
  when: WhenT;
  ui: UiT;
}) {
  const counts = report.counts;
  return (
    <section className="rounded-lg border border-border bg-surface p-4 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Award className="h-4 w-4 text-accent" aria-hidden="true" />
            <h2 className="m-0 text-sm font-bold text-ink">{t("conclusionTitle")}</h2>
            <TechnicalConclusionBadge conclusion={report.technical_conclusion} />
          </div>
          <p className="m-0 text-xs text-ink-muted tabular-nums">
            {t("executionMeta", {
              executionId: report.execution_id,
              protocolId: report.protocol_id,
              when: formatWhen(when, report.completed_at),
            })}
            {" · "}
            <span className="font-medium text-ink">
              {t("totalSummary", {
                rows: counts.total_rows,
                deviations: counts.total_deviations,
              })}
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-sunken px-2.5 py-1.5 text-xs">
          <Lock className="h-3.5 w-3.5 text-pass" aria-hidden="true" />
          <span className="font-medium text-ink-muted">{t("copyHash")}:</span>
          <code className="font-mono text-[11px] text-ink tabular-nums">
            {report.execution_copy_hash.slice(0, 12)}…
          </code>
          <CopyHashButton
            value={report.execution_copy_hash}
            copyLabel={ui("copyHash")}
            copiedLabel={ui("copied")}
          />
        </div>
      </div>

      {/* Per-stage counts */}
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-md border border-border bg-sunken/60 p-3">
          <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
            {t("stages.iq")}
          </div>
          <div className="mt-1 text-lg font-bold text-ink tabular-nums">{counts.iq_total}</div>
          <div className="mt-0.5 text-[11px] text-ink-muted tabular-nums">
            {t("stagePassFail", { passed: counts.iq_passed, failed: counts.iq_failed })}
          </div>
        </div>

        <div className="rounded-md border border-border bg-sunken/60 p-3">
          <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
            {t("stages.oq")}
          </div>
          <div className="mt-1 text-lg font-bold text-ink tabular-nums">{counts.oq_total}</div>
          <div className="mt-0.5 text-[11px] text-ink-muted tabular-nums">
            {t("stagePassFail", { passed: counts.oq_passed, failed: counts.oq_failed })}
          </div>
        </div>

        <div className="rounded-md border border-border bg-sunken/60 p-3">
          <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
            {t("stages.unsplit")}
          </div>
          <div className="mt-1 text-lg font-bold text-ink tabular-nums">{counts.unsplit_total}</div>
          <div className="mt-0.5 text-[11px] text-ink-muted tabular-nums">
            {t("stagePassFail", {
              passed: counts.unsplit_passed,
              failed: counts.unsplit_failed,
            })}
          </div>
        </div>

        <div className="rounded-md border border-border bg-sunken/60 p-3">
          <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
            {t("stages.vendorRef")}
          </div>
          <div className="mt-1 text-lg font-bold text-ink tabular-nums">
            {counts.vendor_reference_count}
          </div>
          <div className="mt-0.5 text-[11px] text-ink-muted">{t("vendorRefHint")}</div>
        </div>
      </div>
    </section>
  );
}

/** Hybrid Test Steps & Retest Lineage table with inline AC/Observed and expandable details. */
export function ReportStepsTable({
  testStepRows,
  deviationsByRequirement,
  deviationNumberById,
  expandedSteps,
  onToggleStep,
  t,
  execT,
  matrixT,
}: {
  testStepRows: readonly ReportStepRow[];
  deviationsByRequirement: ReadonlyMap<string, readonly ReportDeviation[]>;
  deviationNumberById: ReadonlyMap<number, number>;
  expandedSteps: ReadonlySet<string>;
  onToggleStep: (requirement: string) => void;
  t: ReportT;
  execT: ExecT;
  matrixT: MatrixT;
}) {
  if (testStepRows.length === 0) return null;

  return (
    <section className="min-w-0 space-y-3">
      <SectionHeading
        id="report-steps-heading"
        title={t("stepsTitle")}
        count={testStepRows.length}
      />
      <DataTable density="dense" aria-labelledby="report-steps-heading">
        <thead>
          <tr>
            <th scope="col">{execT("colRequirement")}</th>
            <th scope="col">{t("colStageWitness")}</th>
            <th scope="col">{execT("colAcceptance")}</th>
            <th scope="col">{t("colObservedValue")}</th>
            <th scope="col">{t("colAttempts")}</th>
            <th scope="col">{execT("colResult")}</th>
            <th scope="col" className="text-right">
              <span className="sr-only">{t("colDetail")}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {testStepRows.map((row) => {
            const latest = getLatestAttemptVersion(row);
            const activeWitnesses = (latest?.witness_confirmations ?? []).filter((w) => !w.voided);
            const retests = row.attempts.filter((a) => a.retest_deviation_id != null);
            const rowDeviations = deviationsByRequirement.get(row.requirement) ?? [];
            const isExpanded = expandedSteps.has(row.requirement);
            const instruments = latest?.instruments ?? [];

            return (
              <Fragment key={row.requirement}>
                <tr id={`report-step-${row.requirement}`} className="hover:bg-sunken/40">
                  <th
                    scope="row"
                    className="px-3 py-2.5 font-mono font-semibold text-ink tabular-nums"
                  >
                    <div>{row.requirement}</div>
                    <div
                      title={row.text}
                      className="mt-0.5 line-clamp-1 font-sans text-[11px] font-normal text-ink-muted"
                    >
                      {row.text}
                    </div>
                  </th>
                  <td className="px-3 py-2.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StageBadge stage={row.test_step?.stage} />
                      {row.test_step?.witness_required && (
                        <WitnessBadge kind="required" label={t("witnessRequiredBadge")} />
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2.5 text-ink tabular-nums">
                    {row.test_step?.acceptance
                      ? formatValue(matrixT, row.test_step.acceptance)
                      : "—"}
                  </td>
                  <td className="px-3 py-2.5 font-medium text-ink tabular-nums">
                    {formatAttemptValue(execT, row, latest)}
                  </td>
                  <td className="px-3 py-2.5 text-ink tabular-nums">
                    <div>{t("attemptCount", { count: row.attempts.length })}</div>
                    {retests.length > 0 && (
                      <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[11px] text-warn">
                        <GitBranch className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>
                          {retests
                            .map((a) =>
                              t("retestLink", {
                                attempt: a.attempt_number,
                                devId:
                                  (a.retest_deviation_id != null
                                    ? deviationNumberById.get(a.retest_deviation_id)
                                    : undefined) ??
                                  a.retest_deviation_id ??
                                  0,
                              }),
                            )
                            .join(" · ")}
                        </span>
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {latest ? <VerdictBadge verdict={latest.verdict} /> : <span>—</span>}
                      {activeWitnesses.length > 0 && (
                        <WitnessBadge kind="confirmed" label={execT("witnessConfirmedBadge")} />
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2.5 text-right whitespace-nowrap">
                    <Button
                      type="button"
                      variant="quiet"
                      size="sm"
                      aria-expanded={isExpanded}
                      aria-controls={`report-step-detail-${row.requirement}`}
                      aria-label={`${isExpanded ? t("collapseDetail") : t("expandDetail")} ${row.requirement}`}
                      onClick={() => onToggleStep(row.requirement)}
                      className="min-h-6 px-2 text-[11px]"
                    >
                      {isExpanded ? (
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      <span>{isExpanded ? t("collapseDetail") : t("expandDetail")}</span>
                    </Button>
                  </td>
                </tr>
                {isExpanded && (
                  <tr id={`report-step-detail-${row.requirement}`} className="bg-sunken/35">
                    <td colSpan={7} className="px-4 py-3">
                      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                        <div className="space-y-2 rounded-md border border-border bg-surface p-3">
                          <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                            {t("detailInstruments")}
                          </div>
                          {instruments.length > 0 ? (
                            <ul className="m-0 list-none space-y-1 p-0 text-xs">
                              {instruments.map((inst, idx) => (
                                <li
                                  key={`${inst.identifier}-${idx}`}
                                  className="flex flex-wrap items-center justify-between gap-2 text-ink tabular-nums"
                                >
                                  <span className="font-mono font-semibold">{inst.identifier}</span>
                                  <span className="text-[11px] text-ink-muted">
                                    {t("detailCalibrationDue", {
                                      date: inst.calibration_due_date,
                                    })}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          ) : latest?.no_calibrated_instrument_reason ? (
                            <p className="m-0 text-xs text-ink-muted">
                              {latest.no_calibrated_instrument_reason}
                            </p>
                          ) : (
                            <p className="m-0 text-xs text-ink-muted">{t("detailNoInstruments")}</p>
                          )}

                          {latest?.observation && (
                            <div className="border-t border-border pt-2">
                              <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                                {t("detailObservation")}
                              </div>
                              <p className="mt-0.5 mb-0 text-xs text-ink">{latest.observation}</p>
                            </div>
                          )}
                        </div>

                        <div className="space-y-2 rounded-md border border-border bg-surface p-3">
                          <div className="text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                            {t("detailLinkedDeviations")}
                          </div>
                          {rowDeviations.length === 0 ? (
                            <p className="m-0 text-xs text-ink-muted">{t("detailNoDeviations")}</p>
                          ) : (
                            <ul className="m-0 list-none space-y-2 p-0 text-xs">
                              {rowDeviations.map((d) => {
                                const latestInv = d.investigations.at(-1);
                                return (
                                  <li
                                    key={d.id}
                                    className="space-y-1 rounded border border-border bg-sunken/50 p-2.5"
                                  >
                                    <div className="flex flex-wrap items-center gap-2">
                                      <span className="font-mono font-semibold text-ink tabular-nums">
                                        #{d.deviation_number}
                                      </span>
                                      <DeviationStatusBadge status={d.status} />
                                    </div>
                                    <p className="m-0 text-ink">{d.description}</p>
                                    {latestInv && (
                                      <InvestigationCapaDetails
                                        investigation={latestInv.investigation}
                                        capa={latestInv.capa}
                                        t={t}
                                        className="m-0 space-y-1 border-t border-border pt-1.5 text-[11px]"
                                      />
                                    )}
                                  </li>
                                );
                              })}
                            </ul>
                          )}
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </DataTable>
    </section>
  );
}

/** Deduplicated Deviations summary + reconciled Witnessing summary grid. */
export function ReportDeviationsAndWitnessGrid({
  deviations,
  testStepRows,
  onJumpToStep,
  t,
  execT,
  when,
}: {
  deviations: readonly ReportDeviation[];
  testStepRows: readonly ReportStepRow[];
  onJumpToStep?: (requirement: string) => void;
  t: ReportT;
  execT: ExecT;
  when: WhenT;
}) {
  const stepReqSet = new Set(testStepRows.map((r) => r.requirement));
  const witnessSummaryRows = testStepRows.flatMap((row) => {
    const latest = getLatestAttemptVersion(row);
    const active = (latest?.witness_confirmations ?? []).filter((w) => !w.voided);
    const required = Boolean(row.test_step?.witness_required);
    if (!required && active.length === 0) return [];
    return [{ row, required, active }];
  });

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-2">
      <section className="min-w-0 space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="report-deviations-heading"
          title={t("deviationsTitle")}
          count={deviations.length}
        />
        {deviations.length === 0 ? (
          <p className="m-0 text-xs text-ink-muted">{execT("deviationsEmpty")}</p>
        ) : (
          <ul className="m-0 list-none space-y-2 p-0 text-xs">
            {deviations.map((d) => {
              const latestInv = d.investigations.at(-1);
              const linkedToStep = Boolean(d.requirement && stepReqSet.has(d.requirement));
              return (
                <li
                  key={d.id}
                  className="space-y-1.5 rounded-md border border-border bg-sunken/50 px-3 py-2"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-semibold text-ink tabular-nums">
                          #{d.deviation_number}
                        </span>
                        <DeviationStatusBadge status={d.status} />
                        {d.requirement && (
                          <span className="font-mono text-[11px] text-ink-muted">
                            {d.requirement}
                          </span>
                        )}
                      </div>
                      <p className="m-0 text-ink">{d.description}</p>
                    </div>
                    {linkedToStep && d.requirement && onJumpToStep && (
                      <Button
                        type="button"
                        variant="quiet"
                        size="sm"
                        onClick={() => onJumpToStep(d.requirement!)}
                        className="min-h-6 shrink-0 px-2 text-[11px]"
                      >
                        {t("jumpToStepDetail")}
                      </Button>
                    )}
                  </div>
                  {!linkedToStep && latestInv && (
                    <details className="border-t border-border pt-1.5 text-[11px]">
                      <summary className="cursor-pointer font-semibold text-accent">
                        {t("detailInvestigation")} &amp; {t("detailCapa")}
                      </summary>
                      <InvestigationCapaDetails
                        investigation={latestInv.investigation}
                        capa={latestInv.capa}
                        t={t}
                        className="mt-1.5 mb-0 space-y-1"
                      />
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="min-w-0 space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="report-witnessing-heading"
          title={t("witnessingTitle")}
          count={witnessSummaryRows.length}
        />
        {witnessSummaryRows.length === 0 ? (
          <p className="m-0 text-xs text-ink-muted">{t("witnessingEmpty")}</p>
        ) : (
          <ul className="m-0 list-none space-y-2 p-0 text-xs">
            {witnessSummaryRows.map(({ row, required, active }) => (
              <li
                key={row.requirement}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-sunken/50 px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono font-semibold text-ink tabular-nums">
                    {row.requirement}
                  </span>
                  {required ? (
                    <WitnessBadge kind="required" label={t("witnessRequiredBadge")} />
                  ) : (
                    <SubtleTag tone="neutral">{t("witnessOptionalTag")}</SubtleTag>
                  )}
                </div>
                <span className="text-ink-muted tabular-nums">
                  {active.length > 0
                    ? active
                        .map((w) => {
                          const wName = "witness" in w ? w.witness.name : w.name;
                          const wAt = "recorded_at" in w ? w.recorded_at : w.at;
                          return `${wName} (${formatWhen(when, wAt)})`;
                        })
                        .join(", ")
                    : t("witnessUnconfirmed")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

/** Immutable export history table with single-line verification hash copy rows. */
export function ReportExportHistoryTable({
  report,
  t,
  when,
  ui,
}: {
  report: QualificationReportView;
  t: ReportT;
  when: WhenT;
  ui: UiT;
}) {
  return (
    <section className="min-w-0 space-y-3">
      <SectionHeading
        id="report-exports-heading"
        title={t("exportsTitle")}
        count={report.exports.length}
      />
      {report.exports.length === 0 ? (
        <EmptyState title={t("exportsEmptyTitle")}>{t("exportsEmpty")}</EmptyState>
      ) : (
        <DataTable density="dense">
          <thead>
            <tr>
              <th scope="col">{t("colRevision")}</th>
              <th scope="col">{t("colConclusion")}</th>
              <th scope="col">{t("colIssuer")}</th>
              <th scope="col">{t("colRequalDate")}</th>
              <th scope="col">{t("colHashes")}</th>
              <th scope="col" className="text-right">
                {t("colDownload")}
              </th>
            </tr>
          </thead>
          <tbody>
            {report.exports.map((exp) => (
              <tr key={exp.id} className="hover:bg-sunken/40">
                <th scope="row" className="px-3 py-2.5 font-mono font-semibold text-ink tabular-nums">
                  Rev {exp.revision_number}
                </th>
                <td className="px-3 py-2.5">
                  <TechnicalConclusionBadge conclusion={exp.technical_conclusion} size="xs" />
                  {exp.conclusion_note && (
                    <div className="mt-1 max-w-xs text-[11px] text-ink-muted">
                      {exp.conclusion_note}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2.5 text-ink">
                  {exp.electronic_signature ? (
                    <SignatureBadge signature={exp.electronic_signature} compact />
                  ) : (
                    <>
                      <div className="font-medium">{exp.name}</div>
                      <div className="text-[11px] text-ink-muted tabular-nums">
                        {formatWhen(when, exp.at)}
                      </div>
                      <div className="mt-1.5">
                        <SignatureBadge signature={null} compact />
                      </div>
                    </>
                  )}
                </td>
                <td className="px-3 py-2.5 text-ink-muted tabular-nums">
                  {exp.next_requalification_date ?? t("unscheduled")}
                </td>
                <td className="px-3 py-2.5 whitespace-nowrap">
                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2 whitespace-nowrap">
                      <div className="flex items-center gap-1.5 whitespace-nowrap">
                        <span className="inline-block w-8 shrink-0 text-[11px] text-ink-muted">
                          snap:
                        </span>
                        <code className="font-mono text-[11px] text-ink tabular-nums">
                          {exp.snapshot_hash.slice(0, 10)}…
                        </code>
                      </div>
                      <CopyHashButton
                        value={exp.snapshot_hash}
                        copyLabel={ui("copyHash")}
                        copiedLabel={ui("copied")}
                        className="h-6 px-2 text-[11px]"
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2 whitespace-nowrap">
                      <div className="flex items-center gap-1.5 whitespace-nowrap">
                        <span className="inline-block w-8 shrink-0 text-[11px] text-ink-muted">
                          pdf:
                        </span>
                        <code className="font-mono text-[11px] text-ink tabular-nums">
                          {exp.pdf_sha256.slice(0, 10)}…
                        </code>
                      </div>
                      <CopyHashButton
                        value={exp.pdf_sha256}
                        copyLabel={ui("copyHash")}
                        copiedLabel={ui("copied")}
                        className="h-6 px-2 text-[11px]"
                      />
                    </div>
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right whitespace-nowrap">
                  <a
                    href={`/api/executions/${report.execution_id}/qualification-reports/${exp.id}/pdf`}
                    download
                    className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2.5 py-1 text-xs font-semibold text-accent no-underline hover:bg-sunken"
                  >
                    <Download className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("downloadPdf")}</span>
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
    </section>
  );
}
