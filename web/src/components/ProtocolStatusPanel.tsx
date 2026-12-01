"use client";

import { AlertTriangle, ArrowRight, Download, History as HistoryIcon, Info } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useActionState, useState } from "react";

import type { ProtocolEvent, ProtocolView } from "@/api/client";
import type { SigningAuthState } from "@/auth/session";
import type { ProtocolFormActionState } from "@/protocol/actions";
import type { ApprovalControls, ProtocolControls, ProtocolError } from "./AssembledProtocolView";
import { DraftLabels } from "./DraftProtocolPanels";
import { useSigningDialog } from "./useSigningDialog";
import { ElectronicSignatureDialog } from "./ElectronicSignatureDialog";
import { formatWhen } from "./formatWhen";
import { SignatureBadge } from "./SignatureBadge";
import { Alert } from "./ui/Alert";
import { FIELD_BASE_CLASS } from "./ui/FormControls";
import { Modal } from "./ui/Modal";
import { ProtocolStatusBadge } from "./ui/StatusBadge";
import { SubmitButton } from "./ui/SubmitButton";
import { Button, buttonClasses } from "./ui/ui";

type T = ReturnType<typeof useTranslations<"protocol">>;

const TEXTAREA_CLASS = `w-full text-xs ${FIELD_BASE_CLASS}`;

export function StartForm({
  t,
  runId,
  action,
  again,
  hasDraft = false,
  centered = false,
  headingLevel = "h3",
}: {
  t: T;
  runId: string;
  action: ProtocolControls;
  again: boolean;
  /** The run read a Protocol Draft: the Protocol may start from it instead. */
  hasDraft?: boolean;
  centered?: boolean;
  headingLevel?: "h2" | "h3";
}) {
  if (action === null) return null;
  const draftHref = `/runs/${encodeURIComponent(runId)}/draft`;
  const Heading = headingLevel;
  return (
    <div
      className={`grid gap-3 ${hasDraft ? "md:grid-cols-2" : "md:grid-cols-2"} ${centered ? "mx-auto max-w-3xl text-left" : ""}`.trim()}
    >
      {hasDraft ? (
        <form
          action={action.start}
          className="flex flex-col justify-between gap-3 rounded-lg border border-accent/40 bg-accent-soft/20 p-3.5"
        >
          <input type="hidden" name="run_id" value={runId} />
          <input type="hidden" name="from_draft" value="true" />
          <div className="space-y-1.5">
            <Heading className="m-0 text-xs font-bold text-ink">{t("startPaths.hybridTitle")}</Heading>
            <p className="m-0 text-xs text-ink-muted">{t("startPaths.hybridDesc")}</p>
            <DraftLabels t={t} />
          </div>
          <div>
            <SubmitButton variant="primary">{t("draftFlow.start")}</SubmitButton>
          </div>
        </form>
      ) : (
        <div className="flex flex-col justify-between gap-2 rounded-lg border border-dashed border-border-strong bg-sunken/60 p-3.5">
          <div className="space-y-1">
            <Heading className="m-0 text-xs font-bold text-ink">{t("startPaths.hybridTitle")}</Heading>
            <p className="m-0 text-xs text-ink-muted">{t("startPaths.noDraftHint")}</p>
          </div>
          <div>
            <Link
              href={draftHref}
              className="inline-flex items-center gap-1 text-xs font-semibold text-accent no-underline hover:text-accent-hover hover:underline"
            >
              <span>{t("startPaths.toDraftLink")}</span>
              <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            </Link>
          </div>
        </div>
      )}

      <form
        action={action.start}
        className="flex flex-col justify-between gap-3 rounded-lg border border-border bg-surface p-3.5"
      >
        <input type="hidden" name="run_id" value={runId} />
        <div className="space-y-1">
          <Heading className="m-0 text-xs font-bold text-ink">{t("startPaths.matrixTitle")}</Heading>
          <p className="m-0 text-xs text-ink-muted">{t("startPaths.matrixDesc")}</p>
        </div>
        <div>
          <SubmitButton variant={hasDraft ? "soft" : "primary"}>
            {t(again ? "startAgain" : "start")}
          </SubmitButton>
        </div>
      </form>
    </div>
  );
}

/** Chronological protocol lifecycle event timeline. */
export function ProtocolHistory({
  t,
  events,
  headingLevel = "h3",
}: {
  t: T;
  events: readonly ProtocolEvent[];
  headingLevel?: "h2" | "h3";
}) {
  const when = useTranslations("decisions");
  const Heading = headingLevel;
  return (
    <section
      aria-labelledby="protocol-history"
      className="space-y-3 rounded-lg border border-border bg-surface p-4"
    >
      <Heading id="protocol-history" className="m-0 flex items-center gap-2 text-sm font-bold text-ink">
        <HistoryIcon className="h-4 w-4 text-ink-muted" aria-hidden="true" />
        <span>{t("history")}</span>
      </Heading>
      <ol className="m-0 list-decimal space-y-2 pl-5 text-xs tabular-nums">
        {events.map((e) => (
          <li key={e.id} className="space-y-1 text-ink">
            <div>{t(`events.${e.event}`, { name: e.name, when: formatWhen(when, e.at) })}</div>
            {(e.event === "submitted" || e.event === "approved") && (
              <SignatureBadge signature={e.electronic_signature} compact />
            )}
            {e.reason && (
              <div className="rounded border border-border bg-sunken px-2.5 py-1.5 text-ink-muted italic">
                {e.reason}
              </div>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Approve (bound to the submission shown: its event id and hash) and return with a reason
 * inside a Radix Confirmation Modal, for the approving role while Submitted. */
function ApprovalForms({
  t,
  protocol,
  runId,
  approval,
  signingAuth,
  initialReauthTarget,
  error,
}: {
  t: T;
  protocol: ProtocolView;
  runId: string;
  approval: ApprovalControls;
  signingAuth: SigningAuthState;
  initialReauthTarget: string | null;
  error?: ProtocolError;
}) {
  const { open: approveOpen, setOpen: setApproveOpen } = useSigningDialog(
    error,
    initialReauthTarget === "protocol_approval",
  );
  const [returnOpen, setReturnOpen] = useState(false);
  const [returnReason, setReturnReason] = useState("");
  const [returnState, returnFormAction] = useActionState(
    async (prev: ProtocolFormActionState, fd: FormData): Promise<ProtocolFormActionState> => {
      if (approval?.returnInline) {
        const res = await approval.returnInline(prev, fd);
        if (res.ok) {
          setReturnReason("");
          setReturnOpen(false);
        }
        return res;
      }
      if (approval) await approval.return(fd);
      return { ok: true };
    },
    { ok: true },
  );
  const shown = protocol.submission;
  if (protocol.status !== "submitted" || approval === null || shown === null) return null;

  return (
    <div className="space-y-3 rounded-lg border border-info-edge bg-info-soft p-3.5 text-xs text-ink">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="primary" onClick={() => setApproveOpen(true)}>
          {t("approval.approve")}
        </Button>
        <button
          type="button"
          onClick={() => setReturnOpen(true)}
          className="inline-flex cursor-pointer items-center justify-center rounded-md border border-fail-edge bg-surface px-3 py-1.5 text-xs font-semibold text-fail hover:bg-fail-soft"
        >
          {t("approval.return")}
        </button>
      </div>

      <ElectronicSignatureDialog
        open={approveOpen}
        onOpenChange={setApproveOpen}
        title={t("approval.approve")}
        targetSummary={t("status", { id: protocol.id })}
        signatureMeaning="approved"
        contentHash={shown.hash}
        signingAuth={signingAuth}
        signer={signingAuth.signer}
        reauthNextUrl={`/runs/${encodeURIComponent(runId)}/protocol?reauth_target=protocol_approval`}
        action={approval.approve}
        confirmLabel={t("approval.approve")}
        cancelLabel={t("cancel")}
        error={error ? t(`errors.${error}`) : null}
        isReauthError={error === "reauth_required"}
      >
        <input type="hidden" name="run_id" value={runId} />
        <input type="hidden" name="protocol_id" value={protocol.id} />
        <input type="hidden" name="submission_event_id" value={shown.event_id} />
        <input type="hidden" name="hash" value={shown.hash} />
        {protocol.source && protocol.latest_draft_rev != null && (
          <input type="hidden" name="expected_latest_draft_rev" value={protocol.latest_draft_rev} />
        )}
      </ElectronicSignatureDialog>

      <Modal
        open={returnOpen}
        onOpenChange={setReturnOpen}
        size="sm"
        title={t("approval.returnModalTitle")}
        description={t("approval.returnModalDesc")}
      >
        <form action={returnFormAction} className="space-y-3">
          {!returnState.ok && returnState.error && (
            <Alert tone="fail" role="alert">
              {t(`errors.${returnState.error}`)}
            </Alert>
          )}
          <input type="hidden" name="run_id" value={runId} />
          <input type="hidden" name="protocol_id" value={protocol.id} />
          <label className="block space-y-1 text-xs font-medium text-ink">
            <span>{t("approval.returnReason")}</span>
            <textarea
              name="reason"
              required
              rows={3}
              value={returnReason}
              onChange={(e) => setReturnReason(e.target.value)}
              aria-label={t("approval.returnReason")}
              placeholder={t("approval.returnReason")}
              className={TEXTAREA_CLASS}
            />
          </label>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setReturnOpen(false)}>
              {t("cancel")}
            </Button>
            <SubmitButton variant="danger">{t("approval.return")}</SubmitButton>
          </div>
        </form>
      </Modal>
    </div>
  );
}

const LIFECYCLE_STEPS = ["draft", "submitted", "approved"] as const;

/** Compact protocol status header card with 3-step lifecycle indicator, withdraw modal,
 * approve/return, SoD note, or restart after withdrawal. */
export function ProtocolStatusPanel({
  t,
  protocol,
  runId,
  controls,
  approval,
  signingAuth = { oidcMode: false, reauthAuthTime: null, signer: null },
  initialReauthTarget = null,
  error,
  hasDraft = false,
}: {
  t: T;
  protocol: ProtocolView;
  runId: string;
  controls: ProtocolControls;
  approval: ApprovalControls;
  signingAuth?: SigningAuthState;
  initialReauthTarget?: string | null;
  error?: ProtocolError;
  hasDraft?: boolean;
}) {
  const [withdrawOpen, setWithdrawOpen] = useState(false);
  const [withdrawReason, setWithdrawReason] = useState("");
  const [withdrawState, withdrawFormAction] = useActionState(
    async (prev: ProtocolFormActionState, fd: FormData): Promise<ProtocolFormActionState> => {
      if (controls?.withdrawInline) {
        const res = await controls.withdrawInline(prev, fd);
        if (res.ok) {
          setWithdrawReason("");
          setWithdrawOpen(false);
        }
        return res;
      }
      if (controls) await controls.withdraw(fd);
      return { ok: true };
    },
    { ok: true },
  );
  const currentStepIdx =
    protocol.status === "approved" ? 2 : protocol.status === "submitted" ? 1 : 0;
  const latestSubmittedEvent = [...protocol.events]
    .reverse()
    .find((e) => e.event === "submitted");
  const latestApprovedEvent = [...protocol.events]
    .reverse()
    .find((e) => e.event === "approved");

  return (
    <section
      aria-labelledby="protocol-status"
      className="space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 id="protocol-status" className="m-0 text-base font-bold text-ink tabular-nums">
              {t("status", { id: protocol.id })}
            </h2>
            <ProtocolStatusBadge status={protocol.status} full />
            <span
              data-testid="protocol-source-badge"
              className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap tabular-nums ${
                protocol.source
                  ? "border-info-edge bg-info-soft text-info"
                  : "border-border-strong bg-sunken text-ink-muted"
              }`}
            >
              {protocol.source
                ? t("sourceBadgeHybrid", { rev: protocol.source.rev })
                : t("sourceBadgeMatrix")}
            </span>
          </div>
          <p className="m-0 text-xs text-ink-muted tabular-nums">
            {t("startedFrom", { run: protocol.run_id })}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {protocol.status !== "withdrawn" && (
            <ol className="m-0 flex list-none items-center gap-1.5 p-0 text-[11px]">
              {LIFECYCLE_STEPS.map((step, idx) => {
                const done = idx < currentStepIdx;
                const current = idx === currentStepIdx;
                return (
                  <li key={step} className="flex items-center gap-1.5">
                    {idx > 0 && (
                      <span aria-hidden="true" className="text-ink-muted">
                        →
                      </span>
                    )}
                    <span
                      className={`rounded-full border px-2 py-0.5 font-semibold ${
                        current
                          ? "border-accent bg-accent-soft text-accent"
                          : done
                            ? "border-pass-edge bg-pass-soft text-pass"
                            : "border-border bg-sunken text-ink-muted"
                      }`}
                    >
                      {t(`lifecycle.${step}`)}
                    </span>
                  </li>
                );
              })}
            </ol>
          )}

          {protocol.status === "draft" && controls !== null && (
            <Button type="button" variant="danger" size="sm" onClick={() => setWithdrawOpen(true)}>
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("withdraw")}</span>
            </Button>
          )}
        </div>
      </div>

      {protocol.status === "approved" && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-info-edge bg-info-soft px-3 py-2 text-xs text-info">
            <div className="flex items-start gap-2">
              <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("limits.noNewVersion")}</span>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <a
                href={`/api/protocols/${protocol.id}/pdf`}
                className={buttonClasses("secondary", "sm", "text-accent no-underline")}
              >
                <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{t("downloadPdf")}</span>
              </a>
              <Link
                href={`/runs/${encodeURIComponent(runId)}/execution`}
                className="inline-flex items-center gap-1 text-xs font-semibold text-accent no-underline hover:text-accent-hover hover:underline"
              >
                <span>{t("toExecution")}</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              </Link>
            </div>
          </div>
          <SignatureBadge signature={latestApprovedEvent?.electronic_signature} />
        </div>
      )}

      {protocol.status === "submitted" && (
        <SignatureBadge signature={latestSubmittedEvent?.electronic_signature} />
      )}

      {protocol.status === "submitted" && controls !== null && approval === null && (
        <div className="flex items-start gap-2 rounded-md border border-info-edge bg-info-soft px-3 py-2 text-xs text-info">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{t("preparerSubmittedNote")}</span>
        </div>
      )}

      <ApprovalForms
        t={t}
        protocol={protocol}
        runId={runId}
        approval={approval}
        signingAuth={signingAuth}
        initialReauthTarget={initialReauthTarget}
        error={error}
      />

      {protocol.status === "withdrawn" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-sunken px-3.5 py-2.5">
          <p className="m-0 text-xs text-ink-muted">{t("withdrawnNote")}</p>
          <StartForm t={t} runId={runId} action={controls} again hasDraft={hasDraft} />
        </div>
      )}

      {protocol.status === "draft" && controls !== null && (
        <Modal
          open={withdrawOpen}
          onOpenChange={setWithdrawOpen}
          size="sm"
          title={t("withdrawModalTitle")}
          description={t("withdrawModalDesc")}
        >
          <form action={withdrawFormAction} className="space-y-3">
            {!withdrawState.ok && withdrawState.error && (
              <Alert tone="fail" role="alert">
                {t(`errors.${withdrawState.error}`)}
              </Alert>
            )}
            <input type="hidden" name="run_id" value={runId} />
            <input type="hidden" name="protocol_id" value={protocol.id} />
            <label className="block space-y-1 text-xs font-medium text-ink">
              <span>{t("withdrawReason")}</span>
              <textarea
                name="reason"
                required
                rows={3}
                value={withdrawReason}
                onChange={(e) => setWithdrawReason(e.target.value)}
                aria-label={t("withdrawReason")}
                placeholder={t("withdrawReason")}
                className={TEXTAREA_CLASS}
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setWithdrawOpen(false)}>
                {t("cancel")}
              </Button>
              <SubmitButton variant="danger">{t("withdraw")}</SubmitButton>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}
