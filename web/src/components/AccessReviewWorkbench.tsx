"use client";

import { FileCheck2, FileSearch, Upload, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useActionState, useCallback, useEffect, useState } from "react";

import type {
  AccessReviewListResponse,
  AccessReviewPreviewResponse,
  IdpRoster,
} from "@/api/client";
import type { AccessReviewSignError, IssueAccessReviewActionState } from "@/audit/actions";
import {
  parseAndValidateRosterFile,
  parseAndValidateRosterJson,
  restoreAccessReviewReauthDraft,
  saveAccessReviewReauthDraft,
} from "@/audit/rosterClient";
import type { Session, SigningAuthState } from "@/auth/session";
import { AccessReviewHistoryTable } from "@/components/AccessReviewHistoryTable";
import { AccessReviewPreviewPanels } from "@/components/AccessReviewPreviewPanels";
import { ElectronicSignatureDialog } from "@/components/ElectronicSignatureDialog";
import { dayBoundary } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
import { FieldInput, FieldTextarea } from "@/components/ui/FormControls";
import { Button, SectionHeading } from "@/components/ui/ui";

export type IssueAccessReviewAction = (
  prevState: IssueAccessReviewActionState,
  formData: FormData,
) => Promise<IssueAccessReviewActionState>;

function todayInDisplayTz(): string {
  const tz = process.env.NEXT_PUBLIC_TRACEQ_TIMEZONE?.trim() || "Asia/Jakarta";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      timeZone: tz,
    }).formatToParts(new Date());
    const y = parts.find((p) => p.type === "year")?.value;
    const m = parts.find((p) => p.type === "month")?.value;
    const d = parts.find((p) => p.type === "day")?.value;
    if (y && m && d) return `${y}-${m}-${d}`;
  } catch (err) {
    console.warn("Invalid display timezone; falling back to UTC date", err);
  }
  return new Date().toISOString().slice(0, 10);
}

function shiftDays(isoDate: string, deltaDays: number): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(Date.UTC(y!, m! - 1, d! + deltaDays));
  return dt.toISOString().slice(0, 10);
}

function signErrorMessage(
  t: ReturnType<typeof useTranslations<"audit">>,
  error?: AccessReviewSignError,
  detail?: string,
): string {
  if (error) return t(`accessReview.signErrors.${error}`);
  return detail ?? "";
}

/** Client workbench for `/audit/access-review` (#548):
 * period form + optional <=512KB IdP roster JSON, preview via `/api/audit/access-reviews/preview`,
 * ElectronicSignatureDialog (`reviewed`) with fail-safe OIDC re-auth state preservation,
 * and immutable export history table. */
export function AccessReviewWorkbench({
  initialExports,
  session,
  signingAuth = { oidcMode: false, reauthAuthTime: null, signer: null },
  initialReauthTarget = null,
  initialRosterExpected = false,
  initialReauthError = null,
  activeBeforeId,
  issueAction,
}: {
  initialExports: AccessReviewListResponse;
  session: Session;
  signingAuth?: SigningAuthState;
  initialReauthTarget?: string | null;
  initialRosterExpected?: boolean;
  initialReauthError?: string | null;
  activeBeforeId?: number;
  issueAction: IssueAccessReviewAction;
}) {
  const t = useTranslations("audit");
  const router = useRouter();
  const canApprove = session.mayApprove;

  const [todayDate] = useState<string>(() => todayInDisplayTz());
  const [fromDate, setFromDate] = useState<string>(() => shiftDays(todayDate, -30));
  const [toDate, setToDate] = useState<string>(() => todayDate);
  const [reviewNote, setReviewNote] = useState<string>("");

  const [rosterFilename, setRosterFilename] = useState<string | null>(null);
  const [rosterRawJson, setRosterRawJson] = useState<string | null>(null);
  const [rosterParsed, setRosterParsed] = useState<IdpRoster | null>(null);
  const [rosterError, setRosterError] = useState<string | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);

  const [preview, setPreview] = useState<AccessReviewPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [signDialogOpen, setSignDialogOpen] = useState(false);
  const [storageError, setStorageError] = useState<string | null>(null);
  const [rosterRestoreBlockedReason, setRosterRestoreBlockedReason] = useState<string | null>(null);
  const [previewDriftWarning, setPreviewDriftWarning] = useState(false);

  const runPreviewRequest = useCallback(
    async (
      fromAtIso: string,
      toAtIso: string,
      noteText: string,
      roster: IdpRoster | null,
    ): Promise<AccessReviewPreviewResponse | null> => {
      setPreviewLoading(true);
      setPreviewError(null);
      try {
        const res = await fetch("/api/audit/access-reviews/preview", {
          method: "POST",
          headers: { "content-type": "application/json" },
          cache: "no-store",
          body: JSON.stringify({
            from_at: fromAtIso,
            to_at: toAtIso,
            review_note: noteText.trim() === "" ? null : noteText.trim(),
            idp_roster: roster,
          }),
        });
        if (res.status === 401) {
          setPreviewError(t("accessReview.errorUnauthorized"));
          return null;
        }
        if (res.status === 413) {
          setPreviewError(t("accessReview.errorTooLarge"));
          return null;
        }
        if (res.status === 422) {
          setPreviewError(t("accessReview.errorInvalidRange"));
          return null;
        }
        if (!res.ok) {
          setPreviewError(t("accessReview.errorFailed"));
          return null;
        }
        const data = (await res.json()) as AccessReviewPreviewResponse;
        setPreview(data);
        return data;
      } catch (err) {
        setPreviewError(err instanceof Error ? err.message : t("accessReview.errorFailed"));
        return null;
      } finally {
        setPreviewLoading(false);
      }
    },
    [t],
  );

  // Fail-safe OIDC re-auth state preservation & recovery.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (initialReauthTarget !== "access_review" && !initialRosterExpected) return;

    let cancelled = false;
    const timer = setTimeout(() => {
      const restored = restoreAccessReviewReauthDraft(window.sessionStorage);
      if (restored.kind === "none") {
        if (initialRosterExpected) {
          setRosterRestoreBlockedReason("missing_draft");
          setPreview(null);
          setSignDialogOpen(false);
        }
        return;
      }
      if (restored.kind === "error") {
        if (initialRosterExpected) {
          setRosterRestoreBlockedReason(restored.reason);
          setPreview(null);
          setSignDialogOpen(false);
        } else {
          setStorageError(restored.reason);
        }
        return;
      }

      const { draft } = restored;
      let validatedRoster: IdpRoster | null = null;
      if (draft.roster_json !== null) {
        const parsed = parseAndValidateRosterJson(
          draft.roster_json,
          draft.roster_filename ?? "roster.json",
        );
        if (!parsed.ok) {
          setRosterRestoreBlockedReason(
            parsed.kind === "tooLarge" ? `size ${parsed.bytes}` : parsed.reason,
          );
          setPreview(null);
          setSignDialogOpen(false);
          return;
        }
        validatedRoster = parsed.roster;
        setRosterFilename(draft.roster_filename);
        setRosterRawJson(parsed.canonicalJson);
        setRosterParsed(parsed.roster);
      } else if (initialRosterExpected) {
        setRosterRestoreBlockedReason("missing_roster_json");
        setPreview(null);
        setSignDialogOpen(false);
        return;
      }

      setFromDate(draft.period_from.slice(0, 10));
      setToDate(draft.period_to.slice(0, 10));
      setReviewNote(draft.review_note);
      setRosterRestoreBlockedReason(null);

      void runPreviewRequest(
        draft.period_from,
        draft.period_to,
        draft.review_note,
        validatedRoster,
      ).then((freshPreview) => {
        if (cancelled || !freshPreview) return;
        if (freshPreview.content_hash !== draft.expected_preview_hash) {
          setPreviewDriftWarning(true);
          setSignDialogOpen(false);
        } else if (canApprove) {
          setPreviewDriftWarning(false);
          setSignDialogOpen(true);
        }
      });
    }, 0);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [canApprove, initialReauthTarget, initialRosterExpected, runPreviewRequest]);

  const handleRosterFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    setPreview(null);
    setPreviewDriftWarning(false);
    if (!file) {
      setRosterFilename(null);
      setRosterRawJson(null);
      setRosterParsed(null);
      setRosterError(null);
      return;
    }

    const res = await parseAndValidateRosterFile(file);
    if (!res.ok) {
      setRosterFilename(null);
      setRosterRawJson(null);
      setRosterParsed(null);
      if (res.kind === "tooLarge") {
        setRosterError(t("accessReview.rosterTooLarge", { bytes: res.bytes }));
      } else if (res.kind === "invalidJson") {
        setRosterError(t("accessReview.rosterInvalidJson"));
      } else {
        setRosterError(t("accessReview.rosterInvalidSchema", { reason: res.reason }));
      }
      return;
    }

    setRosterFilename(res.filename);
    setRosterRawJson(res.canonicalJson);
    setRosterParsed(res.roster);
    setRosterError(null);
    setRosterRestoreBlockedReason(null);
  };

  const handleClearRoster = () => {
    setRosterFilename(null);
    setRosterRawJson(null);
    setRosterParsed(null);
    setRosterError(null);
    setPreview(null);
    setPreviewDriftWarning(false);
    setFileInputKey((k) => k + 1);
  };

  const handlePreviewSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setPreviewDriftWarning(false);
    setRosterRestoreBlockedReason(null);
    setStorageError(null);
    const fromIso = dayBoundary(fromDate, "start");
    // Backend rejects to_at > db_now (422); clamp end boundary to current instant when toDate is today.
    const toIso =
      toDate === todayDate
        ? new Date(Date.now() - 1000).toISOString()
        : dayBoundary(toDate, "end");
    await runPreviewRequest(fromIso, toIso, reviewNote, rosterParsed);
  };

  const handleBeforeReauth = () => {
    if (typeof window === "undefined" || !preview) return;
    const saved = saveAccessReviewReauthDraft(window.sessionStorage, {
      period_from: preview.from_at,
      period_to: preview.to_at,
      review_note: reviewNote,
      roster_filename: rosterFilename,
      roster_json: rosterRawJson,
      expected_preview_hash: preview.content_hash,
    });
    if (!saved.ok) {
      setStorageError(t("accessReview.storageSaveError", { reason: saved.reason }));
    } else {
      setStorageError(null);
    }
  };

  const [signState, formAction] = useActionState(
    async (prev: IssueAccessReviewActionState, fd: FormData) => {
      const next = await issueAction(prev, fd);
      if (next.ok && next.exportRecord) {
        setSignDialogOpen(false);
        setPreviewDriftWarning(false);
        router.refresh();
      }
      return next;
    },
    { ok: false },
  );

  const reauthNextUrl =
    rosterRawJson !== null
      ? "/audit/access-review?reauth_target=access_review&roster_expected=1"
      : "/audit/access-review?reauth_target=access_review";

  const isSigningBlocked = rosterRestoreBlockedReason !== null || preview === null;

  return (
    <div className="min-w-0 space-y-6">
      {initialReauthError === "mismatch" && (
        <Alert tone="fail" role="alert">
          {t("accessReview.reauthMismatch")}
        </Alert>
      )}

      {storageError && (
        <Alert tone="fail" role="alert">
          {storageError}
        </Alert>
      )}

      {rosterRestoreBlockedReason !== null && (
        <Alert tone="fail" role="alert" title={t("accessReview.rosterRestoreBlockedTitle")}>
          <p className="m-0 text-ink">
            {t("accessReview.rosterRestoreBlockedBody", { reason: rosterRestoreBlockedReason })}
          </p>
        </Alert>
      )}

      {previewDriftWarning && (
        <Alert tone="warn" role="alert">
          {t("accessReview.previewHashChanged")}
        </Alert>
      )}

      {signState.ok && signState.exportRecord && (
        <Alert tone="pass" role="status">
          {t("accessReview.signSuccess", { id: signState.exportRecord.id })}
        </Alert>
      )}

      {/* Period & Optional IdP Roster Form */}
      <section className="space-y-4 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="access-review-form-heading"
          title={t("accessReview.periodFormTitle")}
        />
        <form onSubmit={(e) => void handlePreviewSubmit(e)} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
              <span>{t("accessReview.fromAt")}</span>
              <FieldInput
                type="date"
                name="from_date"
                required
                value={fromDate}
                onChange={(e) => {
                  setFromDate(e.target.value);
                  setPreview(null);
                  setPreviewDriftWarning(false);
                }}
                className="w-full text-xs"
              />
            </label>

            <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
              <span>{t("accessReview.toAt")}</span>
              <FieldInput
                type="date"
                name="to_date"
                required
                value={toDate}
                onChange={(e) => {
                  setToDate(e.target.value);
                  setPreview(null);
                  setPreviewDriftWarning(false);
                }}
                className="w-full text-xs"
              />
            </label>
          </div>

          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("accessReview.reviewNote")}</span>
            <FieldTextarea
              name="review_note"
              rows={2}
              maxLength={2000}
              value={reviewNote}
              onChange={(e) => {
                setReviewNote(e.target.value);
                setPreview(null);
                setPreviewDriftWarning(false);
              }}
              placeholder={t("accessReview.reviewNotePlaceholder")}
              className="w-full text-xs"
            />
          </label>

          <div className="space-y-2 rounded-md border border-border bg-canvas p-3">
            <label
              htmlFor="idp-roster-file"
              className="flex items-center gap-1.5 text-xs font-semibold text-ink"
            >
              <Upload className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
              <span>{t("accessReview.rosterFile")}</span>
            </label>
            <input
              key={fileInputKey}
              id="idp-roster-file"
              type="file"
              accept=".json,application/json"
              onChange={(e) => void handleRosterFileChange(e)}
              className="block w-full text-xs text-ink-muted file:mr-3 file:cursor-pointer file:rounded-md file:border file:border-border-strong file:bg-surface file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-ink hover:file:bg-sunken"
            />
            <p className="m-0 text-[11px] text-ink-muted">{t("accessReview.rosterHint")}</p>

            {rosterParsed && rosterFilename && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-surface px-2.5 py-1.5 text-xs text-ink">
                <span className="tabular-nums">
                  {t("accessReview.rosterAttached", {
                    filename: rosterFilename,
                    count: rosterParsed.users.length,
                    issuer: rosterParsed.issuer,
                  })}
                </span>
                <Button type="button" variant="quiet" size="sm" onClick={handleClearRoster}>
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t("accessReview.rosterClear")}</span>
                </Button>
              </div>
            )}

            {rosterError && (
              <Alert tone="fail" role="alert">
                {rosterError}
              </Alert>
            )}
          </div>

          {previewError && (
            <Alert tone="fail" role="alert">
              {previewError}
            </Alert>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" size="md" disabled={previewLoading}>
              <FileSearch className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                {previewLoading
                  ? t("accessReview.previewing")
                  : t("accessReview.previewButton")}
              </span>
            </Button>
          </div>
        </form>
      </section>

      {/* Preview Results & Signing Section */}
      {preview && (
        <>
          <AccessReviewPreviewPanels preview={preview} />

          <section className="space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs">
            <SectionHeading
              id="access-review-sign-heading"
              title={t("accessReview.signSectionTitle")}
            />
            {!canApprove ? (
              <p className="m-0 text-xs text-ink-muted">{t("accessReview.approverOnly")}</p>
            ) : (
              <div className="space-y-3">
                {signState.error && (
                  <Alert tone="fail" role="alert">
                    {signErrorMessage(t, signState.error, signState.detail)}
                  </Alert>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    variant="primary"
                    size="md"
                    disabled={isSigningBlocked}
                    onClick={() => setSignDialogOpen(true)}
                  >
                    <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("accessReview.signButton")}</span>
                  </Button>
                </div>

                <ElectronicSignatureDialog
                  open={signDialogOpen}
                  onOpenChange={setSignDialogOpen}
                  title={t("accessReview.signDialogTitle")}
                  targetSummary={t("accessReview.signTargetSummary", {
                    from: fromDate,
                    to: toDate,
                  })}
                  signatureMeaning="reviewed"
                  contentHash={preview.content_hash}
                  signingAuth={signingAuth}
                  signer={signingAuth.signer}
                  reauthNextUrl={reauthNextUrl}
                  onBeforeReauth={handleBeforeReauth}
                  action={formAction}
                  confirmLabel={t("accessReview.signButton")}
                  error={
                    signState.error
                      ? signErrorMessage(t, signState.error, signState.detail)
                      : null
                  }
                  isReauthError={signState.error === "reauth_required"}
                >
                  <input type="hidden" name="from_at" value={preview.from_at} />
                  <input type="hidden" name="to_at" value={preview.to_at} />
                  <input type="hidden" name="review_note" value={reviewNote} />
                  <input type="hidden" name="expected_content_hash" value={preview.content_hash} />
                  <input type="hidden" name="idp_roster_json" value={rosterRawJson ?? ""} />
                </ElectronicSignatureDialog>
              </div>
            )}
          </section>
        </>
      )}

      {/* Immutable Export History */}
      <AccessReviewHistoryTable exportsList={initialExports} activeBeforeId={activeBeforeId} />
    </div>
  );
}
