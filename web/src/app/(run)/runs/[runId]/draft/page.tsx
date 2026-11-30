import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import Link from "next/link";
import { notFound } from "next/navigation";

import { api } from "@/api/client";
import { bearerHeaders } from "@/auth/session";
import { DraftUploadView } from "@/components/DraftUploadView";
import { ProtocolDraftView } from "@/components/ProtocolDraftView";
import { EvidenceLabelPill } from "@/components/ui/EvidenceLabelPill";
import { buttonClasses, EmptyState, PageHeader } from "@/components/ui/ui";
import { decisionError, loadDecisions } from "@/decisions/load";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { fetchDemoPresets, fetchDraftUploads, fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

/** The browser tab reads "<screen> · TraceQ" (the root layout's template); translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("draft"))("title") };
}

/** In-workspace Protocol Draft pre-review: shows the empty-state + inline PDF upload when
 * `run.review_package == null`, or the full `ProtocolDraftView` plus collapsible next-revision
 * upload panel when a Review Package is attached. */
export default async function DraftPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<{ error?: string | string[]; selected?: string | string[] }>;
}) {
  const { runId } = await params;
  const query = await searchParams;
  const [t, uploadT, signin] = await Promise.all([
    getTranslations("draft"),
    getTranslations("upload"),
    getTranslations("signin"),
  ]);
  const path = { params: { path: { run_id: runId } } };
  const headers = await bearerHeaders();
  const [run, decisions, draft] = await Promise.all([
    fetchRun(runId),
    loadDecisions(runId),
    headers.authorization
      ? api.GET("/runs/{run_id}/protocol-draft", { ...path, headers }).catch(() => undefined)
      : Promise.resolve(undefined),
  ]);
  decisions.error = decisionError(query.error);
  if (!run) notFound();
  const selected = typeof query.selected === "string" && query.selected.trim() !== "" ? query.selected : null;
  const signInHref = `/signin?next=${encodeURIComponent(`/runs/${encodeURIComponent(runId)}/draft`)}`;
  const heading = (
    <PageHeader
      size="run"
      title={
        <span className="inline-flex flex-wrap items-center gap-2">
          <span>{t("title")}</span>
          <EvidenceLabelPill kind="devOnly">{t("devOnly")}</EvidenceLabelPill>
        </span>
      }
      lead={t("intro")}
    />
  );
  if (decisions.access.mode === "readOnly" && decisions.access.why === "signedOut") {
    return (
      <div className="space-y-3">
        {heading}
        <EmptyState title={t("signedOut")}>
          <p className="m-0 mb-3">{t("signedOutBody")}</p>
          <Link
            href={signInHref}
            className="inline-flex items-center rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent no-underline hover:bg-accent-hover"
          >
            {signin("link")}
          </Link>
        </EmptyState>
      </div>
    );
  }

  const [uploadsRes, demoPresets] = await Promise.all([
    fetchDraftUploads(run.equipment),
    fetchDemoPresets(),
  ]);

  if (!run.review_package) {
    return (
      <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.draft}>
        <div className="space-y-4">
          {heading}
          <EmptyState title={t("emptyStateTitle")}>
            <p className="m-0 mb-3">{t("emptyStateNote")}</p>
            <Link
              href={`/runs/${encodeURIComponent(runId)}/protocol`}
              className={buttonClasses("soft", "md", "no-underline")}
            >
              {t("toProtocolCta")}
            </Link>
          </EmptyState>
          {uploadsRes.kind === "ok" && (
            <DraftUploadView
              initial={uploadsRes.data}
              demoPresets={demoPresets}
              inWorkspace
              currentRunId={runId}
            />
          )}
          {uploadsRes.kind === "forbidden" && (
            <EmptyState title={uploadT("forbiddenTitle")}>{uploadT("forbidden")}</EmptyState>
          )}
          {uploadsRes.kind === "not_enabled" && (
            <EmptyState title={uploadT("notEnabledTitle")}>{uploadT("notEnabled")}</EmptyState>
          )}
        </div>
      </ClientMessagesScope>
    );
  }

  if (draft?.response.status === 404) notFound();
  if (!draft?.data) {
    return (
      <div className="space-y-3">
        {heading}
        <EmptyState title={t("unavailable")}>{t("unavailableBody")}</EmptyState>
      </div>
    );
  }
  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.draft}>
      <div className="space-y-4">
        {heading}
        <ProtocolDraftView
          draft={draft.data}
          runId={runId}
          decisions={decisions}
          initialSelected={selected}
        />
        {uploadsRes.kind === "ok" && (
          <details className="rounded-lg border border-border bg-surface p-4 shadow-xs">
            <summary className="cursor-pointer text-sm font-bold text-ink">
              {t("uploadRevisionHeading")}
            </summary>
            <p className="mt-1 mb-4 text-xs text-ink-muted">{t("uploadRevisionNote")}</p>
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
