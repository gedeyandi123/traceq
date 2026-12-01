import type { Metadata } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations } from "next-intl/server";

import { isOidcMode } from "@/auth/oidc";
import { currentSession } from "@/auth/session";
import { EquipmentRegistryView } from "@/components/EquipmentRegistryView";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { pickClientMessages, ROOT_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { LOCALE } from "@/i18n/request";
import { fetchDemoPresets, fetchDraftUploads, fetchEquipmentList } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const [eq, app] = await Promise.all([getTranslations("equipment"), getTranslations("app")]);
  return { title: { absolute: `${eq("title")} · ${app("title")}` } };
}

/** Equipment-First Home Landing (`/`). */
export default async function HomePage() {
  const [t, signin, allMessages, session] = await Promise.all([
    getTranslations("equipment"),
    getTranslations("signin"),
    getMessages(),
    currentSession(),
  ]);
  const oidcMode = isOidcMode();

  if (session === null) {
    return (
      <div className="space-y-5">
        <PageHeader title={t("title")} lead={t("lead")} size="home" />
        <SignedOutAlert
          message={oidcMode ? t("signedOutBannerOidc") : t("signedOutBanner")}
          signInHref="/signin?next=/"
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      </div>
    );
  }

  const [res, demoPreset] = await Promise.all([fetchEquipmentList(), fetchDemoPresets()]);
  const firstEquipment = res.kind === "ok" ? res.data[0]?.equipment : undefined;
  const uploadProbe =
    session.mayDecide && firstEquipment ? await fetchDraftUploads(firstEquipment) : null;
  const canUploadDraft = uploadProbe !== null && uploadProbe.kind !== "not_enabled";
  const clientMessages = pickClientMessages(allMessages, [...ROOT_CLIENT_NAMESPACES, "equipment"]);

  return (
    <div className="space-y-5">
      {res.kind === "unauthorized" && (
        <>
          <PageHeader title={t("title")} lead={t("lead")} size="home" />
          <SignedOutAlert
            message={oidcMode ? t("signedOutBannerOidc") : t("signedOutBanner")}
            signInHref="/signin?next=/"
            signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
          />
        </>
      )}

      {res.kind === "unavailable" && (
        <>
          <PageHeader title={t("title")} lead={t("lead")} size="home" />
          <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>
        </>
      )}

      {res.kind === "ok" && (
        <NextIntlClientProvider locale={LOCALE} messages={clientMessages}>
          <EquipmentRegistryView
            items={res.data}
            mayDecide={session.mayDecide}
            canUploadDraft={canUploadDraft}
            demoPreset={demoPreset}
          />
        </NextIntlClientProvider>
      )}
    </div>
  );
}
