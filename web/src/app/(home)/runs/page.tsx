import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import Link from "next/link";

import { isOidcMode } from "@/auth/oidc";
import { formatWhen } from "@/components/formatWhen";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { DataTable, EmptyState, ModeBadge, PageHeader } from "@/components/ui/ui";
import { fetchRunsList } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

/** The browser tab reads "<screen> · TraceQ"; translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  const [runs, app] = await Promise.all([getTranslations("runs"), getTranslations("app")]);
  return { title: { absolute: `${runs("title")} · ${app("title")}` } };
}

export default async function RunsPage() {
  const [t, when, signin, res] = await Promise.all([
    getTranslations("runs"),
    getTranslations("decisions"),
    getTranslations("signin"),
    fetchRunsList(),
  ]);
  const oidcMode = isOidcMode();

  return (
    <div className="space-y-5">
      <PageHeader title={t("title")} lead={t("lead")} size="home" />

      {res.kind === "unauthorized" && (
        <SignedOutAlert
          message={t("signedOutBody")}
          signInHref="/signin?next=/runs"
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      )}
      {res.kind === "unavailable" && (
        <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>
      )}
      {res.kind === "ok" && res.data.length === 0 && (
        <EmptyState title={t("emptyTitle")}>{t("empty")}</EmptyState>
      )}

      {res.kind === "ok" && res.data.length > 0 && (
        <DataTable>
          <thead>
            <tr>
              <th scope="col">{t("equipment")}</th>
              <th scope="col">{t("mode")}</th>
              <th scope="col">{t("model")}</th>
              <th scope="col">{t("created")}</th>
              <th scope="col">{t("run")}</th>
            </tr>
          </thead>
          <tbody>
            {res.data.map((r) => (
              <tr key={r.run_id} className="group transition-colors">
                <th scope="row" className="font-semibold text-ink">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/runs/${encodeURIComponent(r.run_id)}`}
                      className="inline-flex items-center gap-1.5 font-bold whitespace-nowrap text-accent no-underline tabular-nums hover:text-accent-hover hover:underline"
                    >
                      <span>{r.equipment}</span>
                      <span className="inline-flex items-center gap-0.5 text-[11px] font-medium text-ink-muted transition-colors group-hover:text-accent">
                        <span>{t("openRow")}</span>
                        <ArrowRight className="h-3 w-3 shrink-0" aria-hidden="true" />
                      </span>
                    </Link>
                    {r.review_package && (
                      <span className="inline-flex items-center rounded-full border border-info-edge bg-info-soft px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap text-info tabular-nums">
                        {`${t("reviewPackageBadge")}: ${r.review_package.doc_id}`}
                      </span>
                    )}
                  </div>
                </th>
                <td>
                  <ModeBadge>{t(r.mode)}</ModeBadge>
                </td>
                <td className="text-xs text-ink-muted">{r.model}</td>
                <td className="text-xs whitespace-nowrap text-ink-muted tabular-nums">
                  {formatWhen(when, r.created)}
                </td>
                <td className="font-mono text-xs text-ink-muted tabular-nums">{r.run_id}</td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      )}
    </div>
  );
}
