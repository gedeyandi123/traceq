"use client";

import { AlertTriangle, Download } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";

import type { AccessReviewListResponse } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { SignatureBadge } from "@/components/SignatureBadge";
import { CopyHashButton } from "@/components/ui/CopyHashButton";
import { buttonClasses, DataTable, EmptyState, SectionHeading } from "@/components/ui/ui";

/** Renders immutable Periodic User-Access Review export history with SignatureBadge,
 * CopyHashButton, PDF download proxy links, and keyset pagination (#548). */
export function AccessReviewHistoryTable({
  exportsList,
  activeBeforeId,
}: {
  exportsList: AccessReviewListResponse;
  activeBeforeId?: number;
}) {
  const t = useTranslations("audit");
  const ui = useTranslations("ui");

  return (
    <section className="min-w-0 space-y-3">
      <SectionHeading
        id="access-review-history-heading"
        title={t("accessReview.historyTitle")}
        count={exportsList.items.length}
      />

      {exportsList.items.length === 0 ? (
        <EmptyState title={t("accessReview.historyEmptyTitle")}>
          {t("accessReview.historyEmpty")}
        </EmptyState>
      ) : (
        <>
          <DataTable density="dense">
            <thead>
              <tr>
                <th scope="col">{t("accessReview.historyCols.idPeriod")}</th>
                <th scope="col">{t("accessReview.historyCols.summary")}</th>
                <th scope="col">{t("accessReview.historyCols.signature")}</th>
                <th scope="col">{t("accessReview.historyCols.hashes")}</th>
                <th scope="col" className="text-right">
                  {t("accessReview.historyCols.download")}
                </th>
              </tr>
            </thead>
            <tbody>
              {exportsList.items.map((exp) => (
                <tr key={exp.id}>
                  <th scope="row" className="font-normal text-ink tabular-nums">
                    <div className="font-mono font-semibold text-ink">#{exp.id}</div>
                    <div className="mt-0.5 text-[11px] text-ink-muted">
                      {formatWhen(t, exp.from_at)} — {formatWhen(t, exp.to_at)}
                    </div>
                    {exp.review_note && (
                      <div className="mt-1 max-w-xs text-[11px] text-ink">{exp.review_note}</div>
                    )}
                  </th>
                  <td className="text-xs text-ink tabular-nums">
                    <div>
                      {t("accessReview.counts.humanPrincipals")}:{" "}
                      <span className="font-semibold">{exp.counts.human_principals}</span>
                    </div>
                    <div className="text-[11px] text-ink-muted">
                      {t("accessReview.counts.simultaneousSod")}:{" "}
                      {exp.counts.simultaneous_sod_conflicts} ·{" "}
                      {t("accessReview.counts.roleChangeSod")}:{" "}
                      {exp.counts.role_change_sod_conflicts}
                    </div>
                    <div className="mt-1 text-[11px] text-ink-muted">
                      {exp.roster ? exp.roster.issuer : t("accessReview.idpStatus.noRoster")}
                    </div>
                    {exp.roster?.stale && (
                      <span className="mt-1 inline-flex items-center gap-1 rounded-full border border-warn-edge bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn">
                        <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>{t("accessReview.staleBadge")}</span>
                      </span>
                    )}
                  </td>
                  <td>
                    <SignatureBadge signature={exp.electronic_signature} compact />
                  </td>
                  <td>
                    <div className="space-y-1">
                      <div className="flex items-center gap-1.5">
                        <span className="text-[11px] text-ink-muted">snap:</span>
                        <code
                          title={exp.snapshot_hash}
                          className="font-mono text-[11px] text-ink tabular-nums"
                        >
                          {exp.snapshot_hash.slice(0, 10)}…
                        </code>
                        <CopyHashButton
                          value={exp.snapshot_hash}
                          copyLabel={ui("copyHash")}
                          copiedLabel={ui("copied")}
                          className="h-6 px-2 text-[11px]"
                        />
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="text-[11px] text-ink-muted">pdf:</span>
                        <code
                          title={exp.pdf_sha256}
                          className="font-mono text-[11px] text-ink tabular-nums"
                        >
                          {exp.pdf_sha256.slice(0, 10)}…
                        </code>
                        <CopyHashButton
                          value={exp.pdf_sha256}
                          copyLabel={ui("copyHash")}
                          copiedLabel={ui("copied")}
                          className="h-6 px-2 text-[11px]"
                        />
                      </div>
                    </div>
                  </td>
                  <td className="text-right whitespace-nowrap">
                    <a
                      href={`/api/audit/access-reviews/${exp.id}/pdf`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={buttonClasses("secondary", "sm", "no-underline")}
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{t("accessReview.downloadPdf")}</span>
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </DataTable>

          <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
            {activeBeforeId !== undefined && (
              <Link
                href="/audit/access-review"
                className={buttonClasses("secondary", "sm", "no-underline")}
              >
                {t("accessReview.backToNewest")}
              </Link>
            )}
            {exportsList.has_more && exportsList.next_before_id !== null && (
              <Link
                href={`/audit/access-review?before_id=${exportsList.next_before_id}`}
                className={buttonClasses("soft", "sm", "no-underline")}
              >
                {t("accessReview.loadOlder")}
              </Link>
            )}
          </div>
        </>
      )}
    </section>
  );
}
