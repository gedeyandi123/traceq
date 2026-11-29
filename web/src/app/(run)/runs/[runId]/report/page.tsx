import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import Link from "next/link";
import { notFound } from "next/navigation";

import { currentSession, signingAuthState } from "@/auth/session";
import { QualificationReportWorkbench } from "@/components/QualificationReportWorkbench";
import { EmptyState } from "@/components/ui/ui";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { approveQualificationReport } from "@/report/actions";
import { fetchExecution, fetchQualificationReport, fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("report"))("title") };
}

/** Qualification Report & Immutable PDF Exports (Step 7). */
export default async function QualificationReportPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<{ reauth_target?: string | string[] }>;
}) {
  const { runId } = await params;
  const query = await searchParams;
  const reauthTarget =
    typeof query.reauth_target === "string" && query.reauth_target.trim() !== ""
      ? query.reauth_target
      : null;
  const t = await getTranslations("report");
  const signin = await getTranslations("signin");

  const [run, session, signingAuth, reportRes, executionRes] = await Promise.all([
    fetchRun(runId),
    currentSession(),
    signingAuthState(),
    fetchQualificationReport(runId),
    fetchExecution(runId),
  ]);
  if (!run) notFound();

  const heading = (
    <div>
      <h1 className="m-0 text-lg font-bold text-ink">{t("title")}</h1>
      <p className="mt-0.5 mb-0 text-xs text-ink-muted">{t("intro")}</p>
    </div>
  );

  const signInHref = `/signin?next=${encodeURIComponent(`/runs/${encodeURIComponent(runId)}/report`)}`;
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

  if (reportRes.kind === "not_found") {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("notCompletedTitle")}>
          <p className="m-0 mb-3">{t("notCompletedBody")}</p>
          <Link
            href={`/runs/${encodeURIComponent(runId)}/execution`}
            className="inline-flex items-center rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent no-underline hover:bg-accent-hover"
          >
            {t("toExecution")}
          </Link>
        </EmptyState>
      </div>
    );
  }

  if (reportRes.kind === "unavailable") {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("unavailable")}>{t("unavailableBody")}</EmptyState>
      </div>
    );
  }

  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.report}>
      <div className="min-w-0 space-y-4">
        {heading}
        <QualificationReportWorkbench
          runId={runId}
          report={reportRes.data}
          execution={executionRes.kind === "ok" ? executionRes.data : null}
          session={session}
          signingAuth={signingAuth}
          initialReauthTarget={reauthTarget}
          approveAction={approveQualificationReport}
        />
      </div>
    </ClientMessagesScope>
  );
}
