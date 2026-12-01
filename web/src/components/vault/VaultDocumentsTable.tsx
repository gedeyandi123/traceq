"use client";

import { FileSpreadsheet, FileText, ScanText } from "lucide-react";
import { useTranslations } from "next-intl";

import type { VaultView } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { DataTable, EmptyState, SectionHeading } from "@/components/ui/ui";

import { formatBytes } from "./vaultHelpers";

interface VaultDocumentsTableProps {
  documents: VaultView["documents"];
}

/** Reference documents table for an equipment vault. */
export function VaultDocumentsTable({ documents }: VaultDocumentsTableProps) {
  const t = useTranslations("vault");
  const when = useTranslations("decisions");

  return (
    <section aria-labelledby="vault-docs-heading" className="space-y-3">
      <SectionHeading
        id="vault-docs-heading"
        title={t("docsHeading")}
        count={documents.length}
        note={t("docsNote")}
      />

      {documents.length === 0 ? (
        <EmptyState title={t("emptyDocsTitle")}>{t("emptyDocs")}</EmptyState>
      ) : (
        <DataTable>
          <thead>
            <tr>
              <th scope="col">{t("colDocId")}</th>
              <th scope="col">{t("colDocType")}</th>
              <th scope="col">{t("colFormat")}</th>
              <th scope="col">{t("colRev")}</th>
              <th scope="col">{t("colPages")}</th>
              <th scope="col">{t("colUploadedBy")}</th>
            </tr>
          </thead>
          <tbody>
            {documents.map((group) => {
              const latest = group.latest;
              return (
                <tr key={group.doc_id} className="transition-colors">
                  <th scope="row" className="font-semibold text-ink">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-mono text-xs font-bold tabular-nums">
                        {group.doc_id}
                      </span>
                      <span className="font-mono text-[11px] font-normal text-ink-muted tabular-nums">
                        {latest.sha256.slice(0, 12)} · {formatBytes(latest.size_bytes)}
                      </span>
                    </div>
                  </th>
                  <td className="text-xs">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded border border-border bg-sunken px-2 py-0.5 font-medium text-ink">
                        {t.has(`docTypes.${group.doc_type}` as Parameters<typeof t.has>[0])
                          ? t(`docTypes.${group.doc_type}` as Parameters<typeof t>[0])
                          : group.doc_type}
                      </span>
                      <span className="text-[11px] text-ink-muted uppercase">
                        {group.language}
                      </span>
                    </div>
                  </td>
                  <td className="text-xs text-ink-muted">
                    <span className="inline-flex items-center gap-1">
                      {latest.format === "xlsx" && (
                        <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      {latest.format === "scan" && (
                        <ScanText className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      {latest.format === "born_digital" && (
                        <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      <span>{t(`formats.${latest.format}`)}</span>
                    </span>
                  </td>
                  <td className="text-xs tabular-nums">
                    <span className="font-semibold text-ink">Rev {latest.rev}</span>
                    {group.revisions.length > 1 && (
                      <span className="ml-1.5 text-[11px] text-ink-muted">
                        ({t("totalRevisions", { count: group.revisions.length })})
                      </span>
                    )}
                  </td>
                  <td className="text-xs text-ink-muted tabular-nums">
                    {t("pagesCount", { count: latest.pages })}
                  </td>
                  <td className="text-xs text-ink-muted">
                    <div className="flex flex-col gap-0.5">
                      <span className="text-ink">{latest.uploaded_by}</span>
                      <span className="text-[11px] tabular-nums">
                        {formatWhen(when, latest.at)}
                      </span>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </DataTable>
      )}
    </section>
  );
}
