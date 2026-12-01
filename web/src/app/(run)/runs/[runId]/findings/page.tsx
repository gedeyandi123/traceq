import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { api } from "@/api/client";
import { bearerHeaders } from "@/auth/session";
import { FindingsView } from "@/components/FindingsView";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { decisionError, loadDecisions } from "@/decisions/load";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

/** The browser tab reads "<screen> · TraceQ" (the root layout's template); translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("findings"))("title") };
}

export default async function FindingsPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<{ error?: string | string[] }>;
}) {
  const { runId } = await params;
  const [t, runsT] = await Promise.all([getTranslations("findings"), getTranslations("runs")]);
  const path = { params: { path: { run_id: runId } }, headers: await bearerHeaders() };
  const [runRes, findings, decisions] = await Promise.all([
    fetchRun(runId),
    api.GET("/runs/{run_id}/findings", path).catch(() => undefined),
    loadDecisions(runId),
  ]);
  decisions.error = decisionError((await searchParams).error);
  if (runRes.kind === "not_found" || findings?.response.status === 404) notFound();
  if (runRes.kind !== "ok" || !findings?.data) {
    return (
      <div className="space-y-4">
        <PageHeader size="run" title={t("title")} lead={t("intro")} />
        <EmptyState title={runsT("unavailableTitle")}>{runsT("unavailable")}</EmptyState>
      </div>
    );
  }
  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.findings}>
      <div className="space-y-4">
        <PageHeader size="run" title={t("title")} lead={t("intro")} />
        <FindingsView findings={findings.data} runId={runId} decisions={decisions} />
      </div>
    </ClientMessagesScope>
  );
}
