import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { api } from "@/api/client";
import { bearerHeaders } from "@/auth/session";
import { LeftOutView } from "@/components/LeftOutView";
import { PageHeader } from "@/components/ui/ui";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

/** The browser tab reads "<screen> · TraceQ" (the root layout's template); translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("leftOut"))("title") };
}

export default async function LeftOutPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  const t = await getTranslations("leftOut");
  const path = { params: { path: { run_id: runId } }, headers: await bearerHeaders() };
  const [run, dropped, completeness] = await Promise.all([
    fetchRun(runId),
    api.GET("/runs/{run_id}/dropped", path),
    api.GET("/runs/{run_id}/completeness", path),
  ]);
  if (!run || !dropped.data) notFound();
  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.leftOut}>
      <div className="space-y-4">
        <PageHeader size="run" title={t("title")} lead={t("intro")} />
        <LeftOutView
          dropped={dropped.data}
          completeness={completeness.data ?? null}
          runId={runId}
        />
      </div>
    </ClientMessagesScope>
  );
}
