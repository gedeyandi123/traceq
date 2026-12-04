import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { currentSession, signingAuthState } from "@/auth/session";
import { AssembledProtocolView, type ProtocolError } from "@/components/AssembledProtocolView";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { decisionError, loadDecisionSummary } from "@/decisions/load";
import { RUN_ROUTE_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import {
  answerMissedNumber,
  answerMissedNumberInline,
  approveProtocol,
  editDraftedTestStep,
  editDraftedTestStepInline,
  giveFindingReasonInline,
  mapDraftStepInline,
  removeTestStep,
  removeTestStepInline,
  returnProtocol,
  returnProtocolInline,
  startProtocol,
  submitProtocol,
  updateRowAttributesInline,
  withdrawProtocol,
  withdrawProtocolInline,
  writeTestStep,
  writeTestStepInline,
} from "@/protocol/actions";
import { fetchProtocol, fetchRun } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

const PROTOCOL_ERRORS: readonly ProtocolError[] = [
  "conflict",
  "conflict_open_protocol",
  "conflict_not_draft",
  "conflict_blocked",
  "conflict_stale_copy",
  "conflict_sod",
  "conflict_existing_step",
  "refused",
  "invalid",
  "forbidden",
  "unauthorized",
  "reauth_required",
  "stale_draft",
  "stale_reference_run",
  "pinned_behind",
  "uploader_approves",
  "failed",
];

/** The browser tab reads "<screen> · TraceQ" (the root layout's template); translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("protocol"))("title") };
}

/** The Protocol assembled in TraceQ from this run (spec #247, ticket #249). The API serves it
 * with a token only; any signed-in role reads it, the deciding role starts, submits and withdraws it
 * and decides its drafted Test Steps, the approving role approves or returns it. */
export default async function ProtocolPage({
  params,
  searchParams,
}: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<{
    error?: string | string[];
    protocolError?: string | string[];
    selected?: string | string[];
    reauth_target?: string | string[];
  }>;
}) {
  const { runId } = await params;
  const query = await searchParams;
  const t = await getTranslations("protocol");
  const [runRes, decisions, session, signingAuth, protocolRes] = await Promise.all([
    fetchRun(runId),
    loadDecisionSummary(runId),
    currentSession(),
    signingAuthState(),
    fetchProtocol(runId),
  ]);
  decisions.error = decisionError(query.error);
  if (runRes.kind === "not_found") notFound();
  const selected = typeof query.selected === "string" && query.selected.trim() !== "" ? query.selected : null;
  const reauthTarget =
    typeof query.reauth_target === "string" && query.reauth_target.trim() !== ""
      ? query.reauth_target
      : null;
  const heading = <PageHeader size="run" title={t("title")} lead={t("intro")} />;
  if (runRes.kind !== "ok") {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("unavailable")}>{t("unavailableBody")}</EmptyState>
      </div>
    );
  }
  const run = runRes.data;
  const access = decisions.access;
  if (access.mode === "readOnly" && access.why !== "noRole") {
    const why = access.why === "notImported" ? "notImported" : "unavailable";
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t(why)}>
          <p className="m-0">{t(`${why}Body`)}</p>
        </EmptyState>
      </div>
    );
  }
  if (protocolRes.kind === "unavailable" || protocolRes.kind === "unauthorized") {
    return (
      <div className="space-y-4">
        {heading}
        <EmptyState title={t("unavailable")}>{t("unavailableBody")}</EmptyState>
      </div>
    );
  }
  return (
    <ClientMessagesScope namespaces={RUN_ROUTE_CLIENT_NAMESPACES.protocol}>
      <div className="space-y-1.5">
        {heading}
        <AssembledProtocolView
          protocol={protocolRes.kind === "ok" ? protocolRes.data : null}
          runId={runId}
          decisions={decisions}
          controls={
            access.mode === "decide"
              ? {
                  start: startProtocol,
                  withdraw: withdrawProtocol,
                  withdrawInline: withdrawProtocolInline,
                  write: writeTestStep,
                  remove: removeTestStep,
                  edit: editDraftedTestStep,
                  answer: answerMissedNumber,
                  submit: submitProtocol,
                  writeInline: writeTestStepInline,
                  removeInline: removeTestStepInline,
                  editInline: editDraftedTestStepInline,
                  answerInline: answerMissedNumberInline,
                  updateAttributesInline: updateRowAttributesInline,
                  mapInline: mapDraftStepInline,
                  giveReasonInline: giveFindingReasonInline,
                }
              : null
          }
          approval={
            session?.mayApprove
              ? {
                  approve: approveProtocol,
                  return: returnProtocol,
                  returnInline: returnProtocolInline,
                }
              : null
          }
          signingAuth={signingAuth}
          initialReauthTarget={reauthTarget}
          error={PROTOCOL_ERRORS.find((e) => e === query.protocolError)}
          initialSelected={selected}
          hasDraft={run.review_package != null}
        />
      </div>
    </ClientMessagesScope>
  );
}
