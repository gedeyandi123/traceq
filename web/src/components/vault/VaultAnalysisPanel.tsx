"use client";

import { ArrowRight, CheckCircle2, Clock, Loader2, Play, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useState } from "react";

import type { UploadJobView, VaultView } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
import { Button, SectionHeading, buttonClasses } from "@/components/ui/ui";

import {
  ID_USD_FORMATTER,
  JOB_TONES,
  formatElapsed,
  type UploadProblem,
} from "./vaultHelpers";

function ElapsedTimer({
  startedAt,
  fallback,
}: {
  startedAt: string | null;
  fallback: string;
}) {
  const [nowMs, setNowMs] = useState<number | null>(null);

  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | undefined;
    const start = () => {
      setNowMs(Date.now());
      clearInterval(timer);
      timer = setInterval(() => setNowMs(Date.now()), 1000);
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") {
        clearInterval(timer);
        timer = undefined;
      } else {
        start();
      }
    };
    if (document.visibilityState !== "hidden") start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return (
    <span aria-live="off" className="font-mono text-xs text-ink-muted tabular-nums">
      {nowMs === null ? "--:--" : formatElapsed(startedAt, fallback, nowMs)}
    </span>
  );
}

function JobStatusIcon({ status }: { status: UploadJobView["status"] }) {
  switch (status) {
    case "queued":
      return <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />;
    case "running":
      return <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />;
    case "succeeded":
      return <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />;
    case "failed":
      return <XCircle className="h-3 w-3 shrink-0" aria-hidden="true" />;
  }
}

interface VaultAnalysisPanelProps {
  vault: VaultView;
  mayDecide: boolean;
  currentUserName: string | null;
  hasOpenJob: boolean;
  pollLost: boolean;
  analyzeBusy: boolean;
  analyzeProblem: UploadProblem | null;
  cancellingId: number | null;
  onAnalyze: () => void;
  onCancelJob: (jobId: number) => void;
}

/** Analysis trigger card and upload/analysis job status table. */
export function VaultAnalysisPanel({
  vault,
  mayDecide,
  currentUserName,
  hasOpenJob,
  pollLost,
  analyzeBusy,
  analyzeProblem,
  cancellingId,
  onAnalyze,
  onCancelJob,
}: VaultAnalysisPanelProps) {
  const t = useTranslations("vault");
  const when = useTranslations("decisions");
  const jobs = vault.jobs;

  return (
    <section aria-labelledby="vault-analysis-heading" className="space-y-3">
      <SectionHeading id="vault-analysis-heading" title={t("analysisHeading")} />

      <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted tabular-nums">
            <span>{t("activeDocsSummary", { count: vault.documents.length })}</span>
            <span aria-hidden="true">·</span>
            <span>
              {t("activePagesSummary", {
                pages: vault.active_pages,
                cap: vault.max_run_pages,
              })}
            </span>
          </div>

          <div>
            {vault.replays_at_zero_usd ? (
              <span className="inline-flex items-center rounded-full border border-info-edge bg-info-soft px-2.5 py-0.5 text-xs font-semibold text-info">
                {t("replayBadge")}
              </span>
            ) : (
              <span className="inline-flex items-center rounded-full border border-border bg-sunken px-2.5 py-0.5 text-xs font-medium text-ink-muted tabular-nums">
                {t("cloudEstimateBadge", {
                  est: ID_USD_FORMATTER.format(vault.estimated_live_usd),
                  remaining: ID_USD_FORMATTER.format(vault.live_remaining_usd),
                })}
              </span>
            )}
          </div>

          {!vault.has_urs && (
            <p className="m-0 text-xs font-medium text-warn">{t("ursRequiredHint")}</p>
          )}
        </div>

        {mayDecide && (
          <Button
            variant="primary"
            size="md"
            type="button"
            disabled={!vault.has_urs || vault.protocol_locked || hasOpenJob || analyzeBusy}
            onClick={onAnalyze}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{analyzeBusy ? t("startingAnalysis") : t("runAnalysis")}</span>
          </Button>
        )}
      </div>

      {analyzeProblem !== null && (
        <Alert tone="fail" role="alert" title={t(`problem.${analyzeProblem}`)} />
      )}

      {pollLost && <Alert tone="fail" role="alert" title={t("pollLost")} />}

      {jobs.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-xs">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-border bg-sunken/70 text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                <th scope="col" className="px-4 py-2.5">
                  {t("colJob")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colJobStatus")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colJobResult")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {jobs.map((job) => (
                <tr key={job.id}>
                  <th scope="row" className="px-4 py-3 text-xs font-semibold text-ink">
                    <div className="flex flex-col gap-0.5">
                      <span>
                        {job.job_kind === "vault_analysis"
                          ? t("jobKindVault")
                          : t("jobKindDraft", { rev: job.rev })}
                      </span>
                      <span className="text-[11px] font-normal text-ink-muted tabular-nums">
                        {t("pagesCount", { count: job.pages })} · {formatWhen(when, job.at)}
                      </span>
                    </div>
                  </th>
                  <td className="px-4 py-3 text-xs">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-semibold ${JOB_TONES[job.status]}`}
                      >
                        <JobStatusIcon status={job.status} />
                        <span>{t(`jobStatus.${job.status}`)}</span>
                      </span>
                      {job.status === "running" && (
                        <ElapsedTimer startedAt={job.started_at} fallback={job.at} />
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs">
                    {job.status === "queued" &&
                      mayDecide &&
                      (!currentUserName || job.name === currentUserName) && (
                        <Button
                          variant="secondary"
                          size="sm"
                          type="button"
                          disabled={cancellingId === job.id}
                          onClick={() => onCancelJob(job.id)}
                        >
                          {cancellingId === job.id ? t("cancelling") : t("cancelJob")}
                        </Button>
                      )}
                    {job.status === "succeeded" && job.run_id !== null && (
                      <Link
                        href={`/runs/${encodeURIComponent(job.run_id)}`}
                        className={buttonClasses("primary", "sm", "no-underline")}
                      >
                        <span>{t("openMatrixAndFindings")}</span>
                        <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                      </Link>
                    )}
                    {job.status === "failed" && (
                      <Alert tone="fail" role="alert" title={t("jobFailedTitle")}>
                        {job.message === "cancelled by user"
                          ? t("jobCancelled")
                          : job.message
                            ? t("jobFailedDetail")
                            : t("jobFailedFallback")}
                      </Alert>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
