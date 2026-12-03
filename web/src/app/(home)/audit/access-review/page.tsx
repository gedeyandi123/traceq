import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { isOidcMode } from "@/auth/oidc";
import { currentSession, signingAuthState } from "@/auth/session";
import { AccessReviewWorkbench } from "@/components/AccessReviewWorkbench";
import { issueAccessReviewAction } from "@/audit/actions";
import { formatDateInputInDisplayTz } from "@/components/formatWhen";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { EmptyState, PageHeader } from "@/components/ui/ui";
import { ClientMessagesScope } from "@/i18n/ClientMessagesScope";
import { fetchAccessReviewExports } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const [audit, app] = await Promise.all([getTranslations("audit"), getTranslations("app")]);
  return { title: { absolute: `${audit("accessReview.title")} · ${app("title")}` } };
}

function firstParam(raw: string | string[] | undefined): string | undefined {
  const value = Array.isArray(raw) ? raw[0] : raw;
  const trimmed = value?.trim();
  return trimmed ? trimmed : undefined;
}

function parsePositiveInt(raw: string | undefined): number | undefined {
  if (!raw || !/^\d+$/.test(raw)) return undefined;
  const parsed = Number(raw);
  return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : undefined;
}

/** Periodic User-Access Review workbench (`/audit/access-review`, #548). */
export default async function AccessReviewPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const raw = await searchParams;
  const reauthTarget = firstParam(raw.reauth_target) ?? null;
  const rosterExpected = firstParam(raw.roster_expected) === "1";
  const reauthError = firstParam(raw.reauth_error) ?? null;
  const beforeId = parsePositiveInt(firstParam(raw.before_id));

  const [t, signin, session, signingAuth, exportsRes] = await Promise.all([
    getTranslations("audit"),
    getTranslations("signin"),
    currentSession(),
    signingAuthState(),
    fetchAccessReviewExports(beforeId),
  ]);

  const oidcMode = isOidcMode();
  const heading = (
    <PageHeader
      title={t("accessReview.title")}
      lead={t("accessReview.lead")}
      size="home"
    />
  );

  if (exportsRes.kind === "unauthorized" || session === null) {
    return (
      <div className="space-y-5">
        {heading}
        <SignedOutAlert
          message={oidcMode ? t("accessReview.signedOutOidc") : t("accessReview.signedOut")}
          signInHref="/signin?next=/audit/access-review"
          signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
        />
      </div>
    );
  }

  if (exportsRes.kind === "unavailable") {
    return (
      <div className="space-y-5">
        {heading}
        <EmptyState title={t("accessReview.unavailableTitle")}>
          {t("accessReview.unavailable")}
        </EmptyState>
      </div>
    );
  }

  return (
    <ClientMessagesScope namespaces={["audit", "signature", "protocol", "decisions"]}>
      <div className="min-w-0 space-y-5">
        {heading}
        <AccessReviewWorkbench
          initialExports={exportsRes.data}
          session={session}
          signingAuth={signingAuth}
          initialTodayDate={formatDateInputInDisplayTz()}
          initialReauthTarget={reauthTarget}
          initialRosterExpected={rosterExpected}
          initialReauthError={reauthError}
          activeBeforeId={beforeId}
          issueAction={issueAccessReviewAction}
        />
      </div>
    </ClientMessagesScope>
  );
}
