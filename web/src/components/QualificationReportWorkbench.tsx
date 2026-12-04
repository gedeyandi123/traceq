"use client";

import { FileCheck2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useActionState, useCallback, useEffect, useMemo, useState } from "react";

import type { ExecutionView, QualificationReportView } from "@/api/client";
import type { Session, SigningAuthState } from "@/auth/session";
import { ElectronicSignatureDialog } from "@/components/ElectronicSignatureDialog";
import {
  type ReportDeviation,
  ReportDeviationsAndWitnessGrid,
  ReportExportHistoryTable,
  ReportStepsTable,
  ReportSummaryCard,
} from "@/components/QualificationReportSections";
import { Alert } from "@/components/ui/Alert";
import { FieldInput, FieldTextarea } from "@/components/ui/FormControls";
import { Button, SectionHeading } from "@/components/ui/ui";
import type { ApproveReportActionState, ReportError } from "@/report/actions";

export type ApproveReportAction = (
  prevState: ApproveReportActionState,
  formData: FormData,
) => Promise<ApproveReportActionState>;

function errorMessage(
  t: ReturnType<typeof useTranslations<"report">>,
  err?: ReportError,
  detail?: string,
): string {
  if (err) return t(`errors.${err}`);
  return detail ?? "";
}

/** Qualification Report Workbench (`/runs/[runId]/report`, Step 7). */
export function QualificationReportWorkbench({
  runId,
  report,
  execution,
  session,
  signingAuth = { oidcMode: false, reauthAuthTime: null, signer: null },
  initialReauthTarget = null,
  approveAction,
}: {
  runId: string;
  report: QualificationReportView;
  execution: ExecutionView | null;
  session: Session | null;
  signingAuth?: SigningAuthState;
  initialReauthTarget?: string | null;
  approveAction: ApproveReportAction;
}) {
  const t = useTranslations("report");
  const sigT = useTranslations("signature");
  const execT = useTranslations("execution");
  const matrixT = useTranslations("matrix");
  const when = useTranslations("decisions");
  const ui = useTranslations("ui");

  const storageKey = `traceq:reauth:report:${runId}`;
  const canApprove = Boolean(session?.mayApprove);

  const [conclusionNote, setConclusionNote] = useState("");
  const [nextDate, setNextDate] = useState("");
  const [expandedSteps, setExpandedSteps] = useState<ReadonlySet<string>>(() => new Set());
  const [signDialogOpen, setSignDialogOpen] = useState(
    () => canApprove && initialReauthTarget === "qualification_report",
  );

  const toggleStepDetail = useCallback((requirement: string) => {
    setExpandedSteps((prev) => {
      const next = new Set(prev);
      if (next.has(requirement)) next.delete(requirement);
      else next.add(requirement);
      return next;
    });
  }, []);

  const handleJumpToStep = useCallback((requirement: string) => {
    setExpandedSteps((prev) => {
      if (prev.has(requirement)) return prev;
      const next = new Set(prev);
      next.add(requirement);
      return next;
    });
    if (typeof window !== "undefined") {
      window.requestAnimationFrame(() => {
        const el = document.getElementById(`report-step-${requirement}`);
        if (el && typeof el.scrollIntoView === "function") {
          const reduced =
            typeof window.matchMedia === "function" &&
            window.matchMedia("(prefers-reduced-motion: reduce)").matches;
          el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        }
      });
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const timer = setTimeout(() => {
      try {
        const saved = window.sessionStorage.getItem(storageKey);
        if (!saved) return;
        const parsed = JSON.parse(saved) as {
          conclusion_note?: unknown;
          next_requalification_date?: unknown;
        };
        if (typeof parsed.conclusion_note === "string" && parsed.conclusion_note.length > 0) {
          setConclusionNote(parsed.conclusion_note);
        }
        if (
          typeof parsed.next_requalification_date === "string" &&
          parsed.next_requalification_date.length > 0
        ) {
          setNextDate(parsed.next_requalification_date);
        }
        window.sessionStorage.removeItem(storageKey);
      } catch {
        // Ignore storage errors.
      }
    }, 0);
    return () => clearTimeout(timer);
  }, [storageKey]);

  const saveFormBeforeReauth = () => {
    if (typeof window === "undefined") return;
    try {
      window.sessionStorage.setItem(
        storageKey,
        JSON.stringify({
          conclusion_note: conclusionNote,
          next_requalification_date: nextDate,
        }),
      );
    } catch {
      // Ignore storage quota errors.
    }
  };

  const [approveState, formAction] = useActionState(
    async (prev: ApproveReportActionState, fd: FormData) => {
      const next = await approveAction(prev, fd);
      if (next.ok && next.submittedAt) {
        setConclusionNote("");
        setNextDate("");
        setSignDialogOpen(false);
      } else if (!next.ok && next.error) {
        if (next.conclusionNote !== undefined) setConclusionNote(next.conclusionNote);
        if (next.nextRequalificationDate !== undefined) setNextDate(next.nextRequalificationDate);
      }
      return next;
    },
    { ok: false },
  );

  const isNotQualified = report.technical_conclusion === "not_qualified";

  const testStepRows = useMemo(() => {
    const frozenRows = execution?.frozen_copy?.rows ?? [];
    const liveRows = execution?.rows ?? [];
    return frozenRows.length > 0
      ? frozenRows.filter((r) => r.kind === "test_step")
      : liveRows.filter((r) => r.kind === "test_step");
  }, [execution]);

  const deviations = useMemo<readonly ReportDeviation[]>(
    () => execution?.frozen_copy?.deviations ?? execution?.deviations ?? [],
    [execution],
  );

  const deviationNumberById = useMemo(
    () => new Map(deviations.map((d) => [d.id, d.deviation_number])),
    [deviations],
  );

  const deviationsByRequirement = useMemo(() => {
    const map = new Map<string, ReportDeviation[]>();
    for (const d of deviations) {
      if (!d.requirement) continue;
      const list = map.get(d.requirement);
      if (list) list.push(d);
      else map.set(d.requirement, [d]);
    }
    return map;
  }, [deviations]);

  return (
    <div className="min-w-0 space-y-6">
      <ReportSummaryCard report={report} t={t} when={when} ui={ui} />

      <ReportStepsTable
        testStepRows={testStepRows}
        deviationsByRequirement={deviationsByRequirement}
        deviationNumberById={deviationNumberById}
        expandedSteps={expandedSteps}
        onToggleStep={toggleStepDetail}
        t={t}
        execT={execT}
        matrixT={matrixT}
      />

      <ReportDeviationsAndWitnessGrid
        deviations={deviations}
        testStepRows={testStepRows}
        onJumpToStep={handleJumpToStep}
        t={t}
        execT={execT}
        when={when}
      />

      {/* ADR 0007 explicit notice */}
      <Alert tone="info" title={t("adrNoticeTitle")}>
        <p className="m-0">
          {report.latest_export?.electronic_signature
            ? sigT(
                report.latest_export.electronic_signature.is_demo
                  ? "demoHonestNote"
                  : "oidcHonestNote",
              )
            : t("adrNoticeBody")}
        </p>
      </Alert>

      {/* Approver issue form */}
      <section className="space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="report-issue-heading"
          title={t("issueTitle")}
          note={
            report.latest_export
              ? t("latestRevision", { rev: report.latest_export.revision_number })
              : t("noExportYet")
          }
        />

        {!canApprove ? (
          <p className="m-0 text-xs text-ink-muted">{t("approverOnly")}</p>
        ) : (
          // Not a <form>: Enter in the date field would submit the approval without the signature
          // dialog. Only the dialog's own form (below) carries the fields and submits.
          <div className="space-y-3">
            {approveState.error && (
              <Alert tone="fail" role="alert">
                {errorMessage(t, approveState.error, approveState.detail)}
              </Alert>
            )}

            {approveState.ok && approveState.submittedAt && (
              <Alert tone="pass" role="status">
                {t("issueSuccess")}
              </Alert>
            )}

            <div className="space-y-1">
              <label
                htmlFor="conclusion-note"
                className="block text-xs font-semibold text-ink"
              >
                {t("conclusionNoteLabel")}
              </label>
              <FieldTextarea
                id="conclusion-note"
                name="conclusion_note"
                value={conclusionNote}
                onChange={(e) => setConclusionNote(e.target.value)}
                rows={3}
                placeholder={t("conclusionNotePlaceholder")}
                className="w-full text-xs"
              />
            </div>

            {!isNotQualified ? (
              <div className="max-w-xs space-y-1">
                <label
                  htmlFor="next-requalification-date"
                  className="block text-xs font-semibold text-ink"
                >
                  {t("nextRequalificationLabel")}
                </label>
                <FieldInput
                  id="next-requalification-date"
                  name="next_requalification_date"
                  type="date"
                  value={nextDate}
                  onChange={(e) => setNextDate(e.target.value)}
                  className="w-full text-xs"
                />
                <p className="m-0 text-[11px] text-ink-muted">{t("nextRequalificationHint")}</p>
              </div>
            ) : (
              <p className="m-0 rounded border border-warn-edge bg-warn-soft px-3 py-2 text-xs text-warn">
                {t("notQualifiedNoRequal")}
              </p>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <Button type="button" variant="primary" onClick={() => setSignDialogOpen(true)}>
                <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("issueButton")}</span>
              </Button>
            </div>

            <ElectronicSignatureDialog
              open={signDialogOpen}
              onOpenChange={setSignDialogOpen}
              title={t("issueButton")}
              targetSummary={`${t("issueTitle")} · ${t("latestRevision", { rev: (report.latest_export?.revision_number ?? 0) + 1 })}`}
              signatureMeaning="approved"
              contentHash={report.execution_copy_hash}
              signingAuth={signingAuth}
              signer={signingAuth.signer}
              reauthNextUrl={`/runs/${encodeURIComponent(runId)}/report?reauth_target=qualification_report`}
              onBeforeReauth={saveFormBeforeReauth}
              action={formAction}
              confirmLabel={t("issueButton")}
              error={
                approveState.error
                  ? errorMessage(t, approveState.error, approveState.detail)
                  : null
              }
              isReauthError={approveState.error === "reauth_required"}
            >
              <input type="hidden" name="run_id" value={runId} />
              <input type="hidden" name="execution_id" value={report.execution_id} />
              <input
                type="hidden"
                name="expected_revision_number"
                value={(report.latest_export?.revision_number ?? 0) + 1}
              />
              <input
                type="hidden"
                name="expected_execution_copy_hash"
                value={report.execution_copy_hash}
              />
              <input type="hidden" name="conclusion_note" value={conclusionNote} />
              <input
                type="hidden"
                name="next_requalification_date"
                value={isNotQualified ? "" : nextDate}
              />
            </ElectronicSignatureDialog>
          </div>
        )}
      </section>

      <ReportExportHistoryTable report={report} t={t} when={when} ui={ui} />
    </div>
  );
}
