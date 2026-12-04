"use client";

import { AlertTriangle, CheckCircle2, Info, ShieldAlert, Terminal, Users } from "lucide-react";
import { useTranslations } from "next-intl";

import type {
  AccessReviewPreviewResponse,
  AccessReviewPrincipalEntry,
  AccessReviewSodFinding,
} from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { localizeRoleSlug } from "@/components/localizeReasons";
import { Alert } from "@/components/ui/Alert";
import { CopyHashButton } from "@/components/ui/CopyHashButton";
import { DataTable, EmptyState, SectionHeading } from "@/components/ui/ui";

function PrincipalFlags({ entry }: { entry: AccessReviewPrincipalEntry }) {
  const t = useTranslations("audit.accessReview.flags");
  const flags: Array<{ key: string; label: string; tone: "warn" | "fail" }> = [];
  if (entry.disabled_with_activity) {
    flags.push({ key: "disabled", label: t("disabledWithActivity"), tone: "fail" });
  }
  if (entry.role_mismatch) {
    flags.push({ key: "mismatch", label: t("roleMismatch"), tone: "warn" });
  }
  if (entry.dormant) {
    flags.push({ key: "dormant", label: t("dormant"), tone: "warn" });
  }
  if (entry.unmatched_in_roster) {
    flags.push({ key: "unmatched", label: t("unmatchedInRoster"), tone: "warn" });
  }

  if (flags.length === 0) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-border bg-sunken px-2 py-0.5 text-[11px] font-medium text-ink-muted">
        <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>{t("none")}</span>
      </span>
    );
  }

  return (
    <div className="flex flex-wrap gap-1">
      {flags.map((f) => (
        <span
          key={f.key}
          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
            f.tone === "fail"
              ? "border-fail-edge bg-fail-soft text-fail"
              : "border-warn-edge bg-warn-soft text-warn"
          }`}
        >
          <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
          <span>{f.label}</span>
        </span>
      ))}
    </div>
  );
}

function SodFindingsTable({
  findings,
  emptyMessage,
}: {
  findings: AccessReviewSodFinding[];
  emptyMessage: string;
}) {
  const t = useTranslations("audit");
  const ui = useTranslations("ui");
  if (findings.length === 0) {
    return <p className="m-0 text-xs text-ink-muted">{emptyMessage}</p>;
  }
  return (
    <DataTable density="dense">
      <thead>
        <tr>
          <th scope="col">{t("accessReview.sodCols.principal")}</th>
          <th scope="col">{t("accessReview.sodCols.pair")}</th>
          <th scope="col">{t("accessReview.sodCols.source")}</th>
          <th scope="col">{t("accessReview.sodCols.detected")}</th>
        </tr>
      </thead>
      <tbody>
        {findings.map((f, idx) => (
          <tr key={`${f.issuer}:${f.subject}:${f.role_a}:${f.role_b}:${f.conflict_kind}:${idx}`}>
            <td>
              <div className="font-semibold text-ink">{f.display_name}</div>
              <div className="font-mono text-[11px] text-ink-muted">{f.subject}</div>
            </td>
            <td className="whitespace-nowrap">
              <span
                title={`${f.role_a} ↔ ${f.role_b}`}
                className="inline-flex items-center gap-1 rounded-full border border-fail-edge bg-fail-soft px-2 py-0.5 text-[11px] font-semibold text-fail"
              >
                <ShieldAlert className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span>
                  {localizeRoleSlug(ui, f.role_a)} ↔ {localizeRoleSlug(ui, f.role_b)}
                </span>
              </span>
            </td>
            <td className="text-ink">{t(`accessReview.sodSource.${f.source}`)}</td>
            <td className="text-ink-muted tabular-nums">
              <div>{f.first_detected_at ? formatWhen(t, f.first_detected_at) : "—"}</div>
              <div>{f.last_detected_at ? formatWhen(t, f.last_detected_at) : "—"}</div>
            </td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}

/** Renders compiled Periodic User-Access Review preview sections (#548). */
export function AccessReviewPreviewPanels({
  preview,
}: {
  preview: AccessReviewPreviewResponse;
}) {
  const t = useTranslations("audit");
  const ui = useTranslations("ui");

  const simultaneousSod = preview.sod_findings.filter((f) => f.conflict_kind === "simultaneous");
  const roleChangeSod = preview.sod_findings.filter(
    (f) => f.conflict_kind === "in_period_role_change",
  );

  const countCards: Array<{ label: string; value: number; highlight?: "fail" | "warn" }> = [
    { label: t("accessReview.counts.humanPrincipals"), value: preview.counts.human_principals },
    {
      label: t("accessReview.counts.simultaneousSod"),
      value: preview.counts.simultaneous_sod_conflicts,
      highlight: preview.counts.simultaneous_sod_conflicts > 0 ? "fail" : undefined,
    },
    {
      label: t("accessReview.counts.roleChangeSod"),
      value: preview.counts.role_change_sod_conflicts,
      highlight: preview.counts.role_change_sod_conflicts > 0 ? "warn" : undefined,
    },
    {
      label: t("accessReview.counts.disabledWithActivity"),
      value: preview.counts.disabled_with_activity,
      highlight: preview.counts.disabled_with_activity > 0 ? "fail" : undefined,
    },
    {
      label: t("accessReview.counts.dormant"),
      value: preview.counts.dormant_principals,
      highlight: preview.counts.dormant_principals > 0 ? "warn" : undefined,
    },
    {
      label: t("accessReview.counts.roleMismatch"),
      value: preview.counts.role_mismatches,
      highlight: preview.counts.role_mismatches > 0 ? "warn" : undefined,
    },
    {
      label: t("accessReview.counts.unmatchedInRoster"),
      value: preview.counts.unmatched_in_roster,
      highlight: preview.counts.unmatched_in_roster > 0 ? "warn" : undefined,
    },
    { label: t("accessReview.counts.systemActors"), value: preview.counts.system_actors },
  ];

  return (
    <div className="space-y-5">
      {/* IdP Reconciliation Posture */}
      <Alert tone="info" title={t("accessReview.reconciliationTitle")}>
        <div className="space-y-1.5 text-ink">
          <p className="m-0">{preview.reconciliation_posture}</p>
          {preview.roster === null ? (
            <p className="m-0 text-[11px] text-ink-muted">{t("accessReview.noRosterNote")}</p>
          ) : (
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink-muted tabular-nums">
              <span>
                {t("accessReview.rosterMeta", {
                  issuer: preview.roster.issuer,
                  exportedAt: formatWhen(t, preview.roster.exported_at),
                  count: preview.roster.user_count,
                  sha256: `${preview.roster.roster_sha256.slice(0, 12)}…`,
                })}
              </span>
              <CopyHashButton
                value={preview.roster.roster_sha256}
                copyLabel={ui("copyHash")}
                copiedLabel={ui("copied")}
                className="h-6 px-2 text-[11px]"
              />
            </div>
          )}
        </div>
      </Alert>

      {preview.roster?.stale && (
        <Alert tone="warn" role="alert" title={t("accessReview.staleWarningTitle")}>
          <p className="m-0 text-ink">{preview.roster.stale_reason}</p>
        </Alert>
      )}

      {/* Summary Counts */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {countCards.map((card) => (
          <div
            key={card.label}
            className={`rounded-md border p-3 ${
              card.highlight === "fail"
                ? "border-fail-edge bg-fail-soft"
                : card.highlight === "warn"
                  ? "border-warn-edge bg-warn-soft"
                  : "border-border bg-surface"
            }`}
          >
            <div className="text-[11px] font-semibold text-ink-muted">{card.label}</div>
            <div
              className={`mt-1 text-lg font-bold tabular-nums ${
                card.highlight === "fail"
                  ? "text-fail"
                  : card.highlight === "warn"
                    ? "text-warn"
                    : "text-ink"
              }`}
            >
              {card.value}
            </div>
          </div>
        ))}
      </div>

      {/* Principals & Activity Table */}
      <section className="space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="access-review-principals-heading"
          title={t("accessReview.principalsTitle")}
          count={preview.principals.length}
        />
        {preview.principals.length === 0 ? (
          <EmptyState title={t("accessReview.principalsEmpty")} />
        ) : (
          <DataTable density="dense" framed={false}>
            <thead>
              <tr>
                <th scope="col">{t("accessReview.principalCols.principal")}</th>
                <th scope="col">{t("accessReview.principalCols.observedRoles")}</th>
                <th scope="col">{t("accessReview.principalCols.idpRoles")}</th>
                <th scope="col">{t("accessReview.principalCols.activity")}</th>
                <th scope="col">{t("accessReview.principalCols.window")}</th>
                <th scope="col">{t("accessReview.principalCols.flags")}</th>
              </tr>
            </thead>
            <tbody>
              {preview.principals.map((entry) => (
                <tr key={`${entry.issuer}:${entry.subject}`}>
                  <td>
                    <div className="flex items-center gap-1.5 font-semibold text-ink">
                      <Users className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                      <span>{entry.display_name}</span>
                    </div>
                    <div className="font-mono text-[11px] text-ink-muted">{entry.subject}</div>
                    <div className="font-mono text-[11px] break-all text-ink-muted">
                      {entry.issuer}
                    </div>
                  </td>
                  <td>
                    {entry.observed_roles && entry.observed_roles.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {entry.observed_roles.map((r) => (
                          <span
                            key={r}
                            title={r}
                            className="inline-flex rounded border border-border bg-sunken px-1.5 py-0.5 text-[11px] font-medium text-ink"
                          >
                            {localizeRoleSlug(ui, r)}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
                  <td>
                    {preview.roster === null ? (
                      <span className="text-ink-muted">{t("accessReview.idpStatus.noRoster")}</span>
                    ) : !entry.in_idp_roster ? (
                      <span className="inline-flex items-center gap-1 text-warn">
                        <Info className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>{t("accessReview.idpStatus.unmatched")}</span>
                      </span>
                    ) : (
                      <div className="space-y-1">
                        <div className="text-[11px] font-medium text-ink">
                          {entry.idp_enabled
                            ? t("accessReview.idpStatus.enabled")
                            : t("accessReview.idpStatus.disabled")}
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {(entry.idp_roles ?? []).map((r) => (
                            <span
                              key={r}
                              title={r}
                              className="inline-flex rounded border border-border bg-sunken px-1.5 py-0.5 text-[11px] font-medium text-ink"
                            >
                              {localizeRoleSlug(ui, r)}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </td>
                  <td className="font-mono whitespace-nowrap text-ink tabular-nums">
                    {entry.audit_actions} / {entry.signatures_oidc} / {entry.signatures_demo}
                  </td>
                  <td className="text-ink-muted tabular-nums">
                    <div>{entry.first_seen ? formatWhen(t, entry.first_seen) : "—"}</div>
                    <div>{entry.last_seen ? formatWhen(t, entry.last_seen) : "—"}</div>
                  </td>
                  <td>
                    <PrincipalFlags entry={entry} />
                  </td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </section>

      {/* SoD Findings split into Simultaneous vs In-Period Role-Change */}
      <section className="space-y-4 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="access-review-sod-heading"
          title={t("accessReview.sodTitle")}
          count={preview.sod_findings.length}
        />

        <div className="space-y-2">
          <h3 className="m-0 text-xs font-semibold text-ink">
            {t("accessReview.sodSimultaneousTitle")} ({simultaneousSod.length})
          </h3>
          <SodFindingsTable
            findings={simultaneousSod}
            emptyMessage={t("accessReview.sodSimultaneousEmpty")}
          />
        </div>

        <div className="space-y-2 border-t border-border pt-3">
          <h3 className="m-0 text-xs font-semibold text-ink">
            {t("accessReview.sodRoleChangeTitle")} ({roleChangeSod.length})
          </h3>
          <SodFindingsTable
            findings={roleChangeSod}
            emptyMessage={t("accessReview.sodRoleChangeEmpty")}
          />
        </div>
      </section>

      {/* Separate System & CLI Actors Section */}
      <section className="space-y-3 rounded-lg border border-border bg-surface p-4 shadow-xs">
        <SectionHeading
          id="access-review-system-actors-heading"
          title={t("accessReview.systemActorsTitle")}
          count={preview.system_actors.length}
        />
        {preview.system_actors.length === 0 ? (
          <p className="m-0 text-xs text-ink-muted">{t("accessReview.systemActorsEmpty")}</p>
        ) : (
          <DataTable density="dense" framed={false}>
            <thead>
              <tr>
                <th scope="col">{t("accessReview.systemCols.actor")}</th>
                <th scope="col">{t("accessReview.systemCols.issuer")}</th>
                <th scope="col">{t("accessReview.systemCols.actions")}</th>
                <th scope="col">{t("accessReview.systemCols.window")}</th>
              </tr>
            </thead>
            <tbody>
              {preview.system_actors.map((sa) => (
                <tr key={`${sa.issuer}:${sa.subject}`}>
                  <td>
                    <div className="flex items-center gap-1.5 font-semibold text-ink">
                      <Terminal className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                      <span>{sa.display_name}</span>
                    </div>
                    <div className="font-mono text-[11px] text-ink-muted">{sa.subject}</div>
                  </td>
                  <td className="font-mono text-ink-muted">{sa.issuer}</td>
                  <td className="font-mono font-semibold text-ink tabular-nums">
                    {sa.audit_actions}
                  </td>
                  <td className="text-ink-muted tabular-nums">
                    <div>{sa.first_seen ? formatWhen(t, sa.first_seen) : "—"}</div>
                    <div>{sa.last_seen ? formatWhen(t, sa.last_seen) : "—"}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        )}
      </section>
    </div>
  );
}
