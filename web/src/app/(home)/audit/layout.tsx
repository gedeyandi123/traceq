import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";

import { AuditSubNav } from "@/components/AuditSubNav";

/** Shared layout for `/audit` and `/audit/access-review` with 2-tab sub-navigation (#548). */
export default async function AuditLayout({ children }: { children: ReactNode }) {
  const t = await getTranslations("audit");
  return (
    <div className="space-y-2">
      <AuditSubNav
        ariaLabel={t("subNav.ariaLabel")}
        trailLabel={t("subNav.trail")}
        accessReviewLabel={t("subNav.accessReview")}
      />
      {children}
    </div>
  );
}
