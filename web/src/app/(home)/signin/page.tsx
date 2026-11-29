import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { signInAction } from "@/auth/actions";
import { isOidcMode, optionalReturnTo } from "@/auth/oidc";
import { listPersonas } from "@/auth/session";
import { SignInView } from "@/components/SignInView";

export const dynamic = "force-dynamic";

/** The browser tab reads "<screen> · TraceQ" (the root layout's template); translations only, no fetch. */
export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("signin"))("title") };
}

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string | string[] }>;
}) {
  const nextPath = optionalReturnTo((await searchParams).next);
  if (isOidcMode()) {
    const loginHref = nextPath
      ? `/api/auth/login?next=${encodeURIComponent(nextPath)}`
      : "/api/auth/login";
    return (
      <SignInView
        personas={[]}
        action={signInAction}
        nextPath={nextPath}
        oidcMode
        oidcLoginHref={loginHref}
      />
    );
  }
  return <SignInView personas={await listPersonas()} action={signInAction} nextPath={nextPath} />;
}
