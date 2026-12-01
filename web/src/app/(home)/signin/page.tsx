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
  searchParams: Promise<{ next?: string | string[]; error?: string | string[] }>;
}) {
  const params = await searchParams;
  const nextPath = optionalReturnTo(params.next);
  const rawError = Array.isArray(params.error) ? params.error[0] : params.error;
  const oidcError = typeof rawError === "string" && rawError.length > 0 ? rawError : undefined;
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
        oidcError={oidcError}
      />
    );
  }
  return <SignInView personas={await listPersonas()} action={signInAction} nextPath={nextPath} />;
}
