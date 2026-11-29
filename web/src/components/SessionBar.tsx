import { signOutAction } from "@/auth/actions";
import { isOidcMode } from "@/auth/oidc";
import { currentSession } from "@/auth/session";
import { SessionMenu } from "@/components/SessionMenu";

/** Who is signed in, with a persona/account dropdown menu and Demo badge when OIDC is off. */
export async function SessionBar() {
  const session = await currentSession();
  return <SessionMenu session={session} signOutAction={signOutAction} oidcMode={isOidcMode()} />;
}
