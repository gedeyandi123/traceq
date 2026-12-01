import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { evalApi } from "@/api/client";
import { EvalView } from "@/components/EvalView";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

/** The browser tab reads "<screen> · TraceQ" (the root layout's template); translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("eval"))("title") };
}

/** The eval screen: the run comes from the system's API, its scores from the harness's. */
export default async function EvalPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  const [t, runsT] = await Promise.all([getTranslations("eval"), getTranslations("runs")]);
  const path = { params: { path: { run_id: runId } } };
  const [runRes, summary] = await Promise.all([
    fetchRun(runId),
    evalApi.GET("/evals/{run_id}", path).catch(() => ({ data: undefined })),
  ]);
  if (runRes.kind === "not_found") notFound();
  if (runRes.kind !== "ok") {
    return (
      <div className="space-y-4">
        <PageHeader size="run" title={t("title")} lead={t("intro")} />
        <EmptyState title={runsT("unavailableTitle")}>{runsT("unavailable")}</EmptyState>
      </div>
    );
  }
  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.eval}>
      <div className="space-y-4">
        <PageHeader size="run" title={t("title")} lead={t("intro")} />
        <EvalView summary={summary.data ?? null} />
      </div>
    </ClientMessagesScope>
  );
}
