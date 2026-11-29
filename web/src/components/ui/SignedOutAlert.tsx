import Link from "next/link";
import type { ReactNode } from "react";

import { Alert } from "./Alert";
import { buttonClasses } from "./ui";

/** Shared OIDC-aware signed-out prompt rendered as an info Alert with a primary sign-in CTA. */
export function SignedOutAlert({
  message,
  signInHref,
  signInLabel,
}: {
  message: ReactNode;
  signInHref: string;
  signInLabel: string;
}) {
  return (
    <Alert tone="info">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="m-0 text-info">{message}</p>
        <Link
          href={signInHref}
          className={buttonClasses("primary", "md", "shrink-0 no-underline")}
        >
          {signInLabel}
        </Link>
      </div>
    </Alert>
  );
}
