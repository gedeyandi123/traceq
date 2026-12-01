import { useTranslations } from "next-intl";

import type { Persona } from "@/auth/session";
import {
  APPROVING_ROLE,
  DECIDING_ROLE,
  EXECUTING_ROLE,
  WITNESSING_ROLE,
} from "@/decisions/vocabulary";
import { initials, resolveRoleKeys, type RoleKey } from "@/lib/persona";

import { Alert } from "./ui/Alert";
import { Button, EmptyState, PageHeader } from "./ui/ui";

const ROLE_BADGE_STYLE: Record<RoleKey, string> = {
  canDecide: "border-accent/30 bg-accent-soft text-accent",
  canApprove: "border-info-edge bg-info-soft text-info",
  canExecute: "border-warn-edge bg-warn-soft text-warn",
  canWitness: "border-pass-edge bg-pass-soft text-pass",
  readOnly: "border-border bg-sunken text-ink-muted",
};

/** The sign-in screen: the demo personas as cards, each with its role as a label and labelled
 * as demo identities (ADR 0005). No password. The action runs on the Next.js server; the token
 * never reaches client-side JavaScript. */
export function SignInView({
  personas,
  action,
  nextPath,
  oidcMode = false,
  oidcLoginHref = "/api/auth/login",
  oidcError,
}: {
  personas: readonly Persona[] | null;
  action: (formData: FormData) => void | Promise<void>;
  nextPath?: string;
  oidcMode?: boolean;
  oidcLoginHref?: string;
  oidcError?: string;
}) {
  const t = useTranslations("signin");
  if (oidcMode) {
    const oidcErrorMessage = oidcError
      ? t.has(`oidcErrors.${oidcError}` as Parameters<typeof t.has>[0])
        ? t(`oidcErrors.${oidcError}` as Parameters<typeof t>[0])
        : t("oidcErrors.oidc_failed")
      : null;
    return (
      <div className="mx-auto max-w-xl space-y-5">
        <PageHeader title={t("title")} lead={t("oidcNote")} size="home" />
        {oidcErrorMessage && (
          <Alert tone="fail" role="alert">
            <p className="m-0">{oidcErrorMessage}</p>
          </Alert>
        )}
        <div className="rounded-lg border border-border bg-surface p-5 shadow-xs">
          <a
            href={oidcLoginHref}
            className="inline-flex h-9 w-full items-center justify-center rounded-md border border-accent bg-accent px-4 text-sm font-semibold text-on-accent no-underline transition-colors hover:bg-accent-hover"
          >
            {t("oidcSignIn")}
          </a>
        </div>
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <PageHeader title={t("title")} lead={t("lead")} size="home" />

      <Alert tone="info">
        <p className="m-0 leading-relaxed">{t("demoNote")}</p>
      </Alert>

      {personas === null && <EmptyState title={t("unavailable")} />}
      {personas?.length === 0 && <EmptyState title={t("empty")} />}

      <ul className="m-0 grid list-none grid-cols-1 gap-4 p-0 sm:grid-cols-2 lg:grid-cols-3">
        {personas?.map((p) => {
          const flags = {
            mayDecide: p.roles.includes(DECIDING_ROLE),
            mayApprove: p.roles.includes(APPROVING_ROLE),
            mayExecute: p.roles.includes(EXECUTING_ROLE),
            mayWitness: p.roles.includes(WITNESSING_ROLE),
          };
          const roleKeys = resolveRoleKeys(flags);
          const primaryRole = roleKeys[0] ?? "readOnly";
          const avatarStyle = ROLE_BADGE_STYLE[primaryRole];
          return (
            <li
              key={p.username}
              className="rounded-lg border border-border bg-surface p-4 shadow-xs transition-colors hover:border-border-strong"
            >
              <form action={action} className="flex h-full flex-col justify-between gap-4">
                <input type="hidden" name="username" value={p.username} />
                {nextPath && <input type="hidden" name="next" value={nextPath} />}
                <div className="space-y-2.5">
                  <div className="flex items-start gap-3">
                    <span
                      aria-hidden="true"
                      className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full border text-sm font-bold ${avatarStyle}`}
                    >
                      {initials(p.name)}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div title={p.name} className="truncate text-sm font-bold text-ink">
                        {p.name}
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1">
                        <span className="sr-only">{t("role")}: </span>
                        {roleKeys.map((roleKey) => (
                          <span
                            key={roleKey}
                            className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${ROLE_BADGE_STYLE[roleKey]}`}
                          >
                            {t(roleKey)}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                  <div className="space-y-1 text-xs leading-relaxed text-ink-muted">
                    {roleKeys.map((roleKey) => (
                      <p key={roleKey} className="m-0">
                        {t(`roleDesc.${roleKey}`)}
                      </p>
                    ))}
                  </div>
                </div>

                <Button type="submit" variant="soft" className="w-full justify-center">
                  {t("as", { name: p.name })}
                </Button>
              </form>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
