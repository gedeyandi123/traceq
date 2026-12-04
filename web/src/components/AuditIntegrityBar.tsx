"use client";

import { RefreshCw, ShieldCheck, ShieldOff } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import type { AuditChainHeadView, AuditIntegrityView } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
import { CopyHashButton } from "@/components/ui/CopyHashButton";
import { Button } from "@/components/ui/ui";

type IntegrityFetchState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "ok"; data: AuditIntegrityView }
  | { kind: "error"; reason: "unauthorized" | "timeout" | "failed" };

/** Client island on `/audit` displaying current Postgres `chain_head` and triggering
 * on-demand in-DB hash-chain verification (`GET /api/audit/integrity`, #548).
 *
 * Regulatory posture (`docs/DESIGN.md` §4a):
 * - Hash match renders a neutral badge (`ShieldCheck` + `"Rantai hash cocok"`), never green `pass`
 *   and never `"Terverifikasi"` or `"compliant"`.
 * - Red `fail` renders only when `in_db_chain_valid === false` or the check itself errors. */
export function AuditIntegrityBar({ chainHead }: { chainHead: AuditChainHeadView }) {
  const t = useTranslations("audit");
  const ui = useTranslations("ui");
  const [state, setState] = useState<IntegrityFetchState>({ kind: "idle" });

  const handleVerify = async () => {
    setState({ kind: "loading" });
    try {
      const response = await fetch("/api/audit/integrity", {
        method: "GET",
        cache: "no-store",
      });
      if (response.status === 401) {
        setState({ kind: "error", reason: "unauthorized" });
        return;
      }
      if (response.status === 503) {
        setState({ kind: "error", reason: "timeout" });
        return;
      }
      if (!response.ok) {
        setState({ kind: "error", reason: "failed" });
        return;
      }
      const data = (await response.json()) as AuditIntegrityView;
      if (typeof data.in_db_chain_valid !== "boolean" || typeof data.checked_rows !== "number") {
        setState({ kind: "error", reason: "failed" });
        return;
      }
      setState({ kind: "ok", data });
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        setState({ kind: "error", reason: "timeout" });
      } else {
        setState({ kind: "error", reason: "failed" });
      }
    }
  };

  const hasEntries = chainHead.chain_seq > 0;

  return (
    <section
      aria-labelledby="audit-integrity-heading"
      className="space-y-2 rounded-lg border border-border bg-surface px-3 py-1.5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1">
          <h2 id="audit-integrity-heading" className="m-0 text-xs font-semibold text-ink">
            {t("integrity.heading")}
          </h2>
          {hasEntries ? (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted tabular-nums">
              <span>· {t("integrity.chainHeadLabel")}:</span>
              <span className="font-mono font-semibold text-ink">
                #{chainHead.chain_seq} · v{chainHead.hash_scheme_version}
              </span>
              {chainHead.entry_at && (
                <>
                  <span>·</span>
                  <span>{formatWhen(t, chainHead.entry_at)}</span>
                </>
              )}
              <code
                title={chainHead.entry_hash}
                className="rounded bg-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink tabular-nums"
              >
                {chainHead.entry_hash.slice(0, 12)}…
              </code>
              <CopyHashButton
                value={chainHead.entry_hash}
                copyLabel={ui("copyHash")}
                copiedLabel={ui("copied")}
                className="h-6 px-2 text-[11px]"
              />
            </div>
          ) : (
            <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
              <span aria-hidden="true">·</span>
              <span>{t("integrity.emptyChain")}</span>
            </span>
          )}
        </div>

        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={state.kind === "loading"}
          onClick={() => void handleVerify()}
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${state.kind === "loading" ? "motion-safe:animate-spin" : ""}`}
            aria-hidden="true"
          />
          <span>
            {state.kind === "loading" ? t("integrity.checking") : t("integrity.checkButton")}
          </span>
        </Button>
      </div>

      {state.kind === "ok" && (
        <div className="space-y-2 border-t border-border pt-2.5 text-xs">
          {state.data.in_db_chain_valid ? (
            <div role="status" className="flex flex-wrap items-center gap-2">
              {/* Neutral tone only — hash match is never green pass (docs/DESIGN.md §4a). */}
              <span
                data-testid="audit-integrity-badge"
                className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] font-semibold text-ink-muted"
              >
                <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                <span>{t("integrity.matchBadge")}</span>
              </span>
              <span className="text-ink-muted tabular-nums">
                {t("integrity.checkedRows", { count: state.data.checked_rows })}
              </span>
              {state.data.head_chain_seq > 0 && (
                <code
                  title={state.data.head_entry_hash}
                  className="rounded bg-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink tabular-nums"
                >
                  #{state.data.head_chain_seq} · {state.data.head_entry_hash.slice(0, 12)}…
                </code>
              )}
            </div>
          ) : (
            <div
              role="alert"
              className="flex flex-wrap items-center gap-2 rounded-md border border-fail-edge bg-fail-soft px-3 py-2 text-fail"
            >
              <span
                data-testid="audit-integrity-badge"
                className="inline-flex items-center gap-1.5 text-xs font-semibold"
              >
                <ShieldOff className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{t("integrity.brokenBadge")}</span>
              </span>
              <span className="tabular-nums">
                {t("integrity.checkedRows", { count: state.data.checked_rows })}
              </span>
              {state.data.first_broken_seq !== null && (
                <span className="font-mono font-semibold tabular-nums">
                  {t("integrity.brokenAt", { seq: state.data.first_broken_seq })}
                </span>
              )}
            </div>
          )}

          <p className="m-0 text-[11px] leading-relaxed text-ink-muted">{t("integrity.offDbNote")}</p>
        </div>
      )}

      {state.kind === "error" && (
        <Alert tone="fail" role="alert">
          {state.reason === "unauthorized"
            ? t("integrity.errorUnauthorized")
            : state.reason === "timeout"
              ? t("integrity.errorTimeout")
              : t("integrity.errorFailed")}
        </Alert>
      )}
    </section>
  );
}
