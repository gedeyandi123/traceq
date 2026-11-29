import type { Metadata } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations } from "next-intl/server";

import { isOidcMode } from "@/auth/oidc";
import { DraftUploadView } from "@/components/DraftUploadView";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { pickClientMessages, ROOT_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { LOCALE } from "@/i18n/request";
import { fetchDraftUploads } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const [t, app] = await Promise.all([getTranslations("upload"), getTranslations("app")]);
  return { title: { absolute: `${t("title")} · ${app("title")}` } };
}

/** Upload of a Protocol Draft revision for one Equipment (`/equipment/[equipment]/upload`). */
export default async function UploadPage({ params }: { params: Promise<{ equipment: string }> }) {
  const { equipment } = await params;
  const [t, signin, allMessages] = await Promise.all([
    getTranslations("upload"),
    getTranslations("signin"),
    getMessages(),
  ]);
  const oidcMode = isOidcMode();
  const clientMessages = pickClientMessages(allMessages, [...ROOT_CLIENT_NAMESPACES, "upload"]);
  const res = await fetchDraftUploads(equipment);

  return (
    <div className="space-y-5">
      <PageHeader title={`${t("title")} · ${equipment}`} lead={t("lead")} />

      {res.kind === "unauthorized" && (
        <SignedOutAlert
          message={t("signedOut")}
          signInHref={`/signin?next=/equipment/${encodeURIComponent(equipment)}/upload`}
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      )}
      {res.kind === "forbidden" && (
        <EmptyState title={t("forbiddenTitle")}>{t("forbidden")}</EmptyState>
      )}
      {res.kind === "not_enabled" && (
        <EmptyState title={t("notEnabledTitle")}>{t("notEnabled")}</EmptyState>
      )}
      {res.kind === "unavailable" && (
        <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>
      )}
      {res.kind === "ok" && (
        <NextIntlClientProvider locale={LOCALE} messages={clientMessages}>
          <DraftUploadView initial={res.data} />
        </NextIntlClientProvider>
      )}
    </div>
  );
}
