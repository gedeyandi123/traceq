import type { Metadata } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations } from "next-intl/server";
import Link from "next/link";

import { isOidcMode } from "@/auth/oidc";
import { currentSession } from "@/auth/session";
import { EquipmentVaultView } from "@/components/EquipmentVaultView";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { EmptyState, PageHeader, buttonClasses } from "@/components/ui/ui";
import { pickClientMessages, ROOT_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { LOCALE } from "@/i18n/request";
import { fetchDemoPresets, fetchEquipmentList, fetchEquipmentVault } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ equipment: string }>;
}): Promise<Metadata> {
  const { equipment } = await params;
  const [t, app] = await Promise.all([getTranslations("vault"), getTranslations("app")]);
  return { title: { absolute: `${t("title")} · ${equipment} · ${app("title")}` } };
}

/** Reference Document Vault Workbench (`/equipment/[equipment]/documents`). */
export default async function EquipmentDocumentsPage({
  params,
}: {
  params: Promise<{ equipment: string }>;
}) {
  const { equipment } = await params;
  const [t, signin, allMessages, session] = await Promise.all([
    getTranslations("vault"),
    getTranslations("signin"),
    getMessages(),
    currentSession(),
  ]);
  const oidcMode = isOidcMode();
  const signInHref = `/signin?next=${encodeURIComponent(`/equipment/${equipment}/documents`)}`;

  if (session === null) {
    return (
      <div className="space-y-5">
        <PageHeader title={`${t("title")} · ${equipment}`} lead={t("lead")} size="home" />
        <SignedOutAlert
          message={oidcMode ? t("signedOutOidc") : t("signedOut")}
          signInHref={signInHref}
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      </div>
    );
  }

  const [res, demoPreset, equipmentListRes] = await Promise.all([
    fetchEquipmentVault(equipment),
    fetchDemoPresets(),
    fetchEquipmentList(),
  ]);
  const equipmentSummary =
    equipmentListRes.kind === "ok"
      ? equipmentListRes.data.find(
          (item) => item.equipment.toLowerCase() === equipment.toLowerCase(),
        )
      : undefined;
  const clientMessages = pickClientMessages(allMessages, [
    ...ROOT_CLIENT_NAMESPACES,
    "vault",
    "decisions",
  ]);

  return (
    <div className="space-y-5">
      <PageHeader
        title={`${t("title")} · ${equipment}`}
        lead={t("lead")}
        size="home"
        trailing={
          <Link href="/" className={buttonClasses("secondary", "sm")}>
            {t("backToRegistry")}
          </Link>
        }
      />

      {res.kind === "unauthorized" && (
        <SignedOutAlert
          message={oidcMode ? t("signedOutOidc") : t("signedOut")}
          signInHref={signInHref}
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      )}

      {res.kind === "forbidden" && (
        <EmptyState title={t("forbiddenTitle")}>{t("forbidden")}</EmptyState>
      )}

      {res.kind === "not_found" && (
        <EmptyState title={t("notFoundTitle")}>{t("notFound")}</EmptyState>
      )}

      {res.kind === "unavailable" && (
        <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>
      )}

      {res.kind === "ok" && (
        <NextIntlClientProvider locale={LOCALE} messages={clientMessages}>
          <EquipmentVaultView
            initial={res.data}
            mayDecide={session.mayDecide}
            demoPreset={demoPreset}
            currentUserName={session.name}
            runCount={equipmentSummary?.run_count ?? 0}
            latestRunId={equipmentSummary?.latest_run?.run_id ?? null}
          />
        </NextIntlClientProvider>
      )}
    </div>
  );
}
