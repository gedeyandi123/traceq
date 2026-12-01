import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import Link from "next/link";
import { notFound } from "next/navigation";

import { currentSession } from "@/auth/session";
import { DraftUploadView } from "@/components/DraftUploadView";
import { RoundsWorkbench } from "@/components/RoundsWorkbench";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { closeReviewRound, exportPreReviewReport } from "@/rounds/actions";
import { fetchDemoPresets, fetchDraftUploads, fetchRounds, fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("rounds"))("title") };
}

/** Equipment Document Versions, Review Rounds & Diff, and Pre-review Report PDF exports (Step 6). */
export default async function RoundsPage({
  params,
}: {
  params: Promise<{ runId: string }>;
}) {
  const { runId } = await params;
  const t = await getTranslations("rounds");
  const draftT = await getTranslations("draft");
  const signin = await getTranslations("signin");

  const runPromise = fetchRun(runId);
  const uploadsPromise = runPromise.then((r) => (r ? fetchDraftUploads(r.equipment) : null));
  const [run, session, roundsRes, demoPresets, uploadsRes] = await Promise.all([
    runPromise,
    currentSession(),
    fetchRounds(runId),
    fetchDemoPresets(),
    uploadsPromise,
  ]);
  if (!run) notFound();

  const heading = <PageHeader size="run" title={t("title")} lead={t("intro")} />;

  const signInHref = `/signin?next=${encodeURIComponent(`/runs/${encodeURIComponent(runId)}/rounds`)}`;
  if (session === null) {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("signedOut")}>
          <p className="m-0">{t("signedOutBody")}</p>
          <div className="mt-3">
            <Link
              href={signInHref}
              className="inline-flex items-center rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent no-underline hover:bg-accent-hover"
            >
              {signin("link")}
            </Link>
          </div>
        </EmptyState>
      </div>
    );
  }

  if (roundsRes.kind === "not_found") {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("notFound")} />
      </div>
    );
  }

  if (roundsRes.kind === "unavailable") {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("unavailable")}>{t("unavailableBody")}</EmptyState>
      </div>
    );
  }

  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.rounds}>
      <div className="space-y-4">
        {heading}
        <RoundsWorkbench
          runId={runId}
          data={roundsRes.data}
          session={session}
          closeRoundAction={closeReviewRound}
          exportReportAction={exportPreReviewReport}
        />
        {uploadsRes?.kind === "ok" && (
          <details className="rounded-lg border border-border bg-surface p-4 shadow-xs">
            <summary className="cursor-pointer text-sm font-bold text-ink">
              {draftT("uploadRevisionHeading")}
            </summary>
            <p className="mt-1 mb-4 text-xs text-ink-muted">{draftT("uploadRevisionNote")}</p>
            <DraftUploadView
              initial={uploadsRes.data}
              demoPresets={demoPresets}
              inWorkspace
              currentRunId={runId}
            />
          </details>
        )}
      </div>
    </ClientMessagesScope>
  );
}
