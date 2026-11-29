import { getTranslations } from "next-intl/server";
import Link from "next/link";

import { isOidcMode } from "@/auth/oidc";
import { buttonClasses, EmptyState } from "@/components/ui/ui";

/** What a signed-out viewer sees in place of a run screen: the run routes need a token, so
 * without a session there is nothing to show but the way to sign in. */
export async function signedOutPrompt(next: string) {
  const t = await getTranslations("runs");
  const signin = await getTranslations("signin");
  const oidcMode = isOidcMode();
  return (
    <EmptyState title={t("signedOutTitle")}>
      <p className="m-0 mb-3">{t("signedOutBody")}</p>
      <Link
        href={`/signin?next=${encodeURIComponent(next)}`}
        className={buttonClasses("primary", "md", "no-underline")}
      >
        {oidcMode ? signin("linkOidc") : signin("link")}
      </Link>
    </EmptyState>
  );
}
