import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { isOidcMode } from "@/auth/oidc";
import { EquipmentRegistryView } from "@/components/EquipmentRegistryView";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { fetchEquipmentList } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const [eq, app] = await Promise.all([getTranslations("equipment"), getTranslations("app")]);
  return { title: { absolute: `${eq("title")} · ${app("title")}` } };
}

/** Equipment Registry (`/equipment`, Step 7). */
export default async function EquipmentPage() {
  const t = await getTranslations("equipment");
  const signin = await getTranslations("signin");
  const oidcMode = isOidcMode();
  const res = await fetchEquipmentList();

  return (
    <div className="space-y-5">
      <PageHeader title={t("title")} lead={t("lead")} />

      {res.kind === "unauthorized" && (
        <SignedOutAlert
          message={oidcMode ? t("signedOutBannerOidc") : t("signedOutBanner")}
          signInHref="/signin?next=/equipment"
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      )}

      {res.kind === "unavailable" && (
        <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>
      )}

      {res.kind === "ok" && <EquipmentRegistryView items={res.data} />}
    </div>
  );
}
