"use client";

import { ChevronDown, LogOut, UserRoundCog } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { switchPersonaAction } from "@/auth/actions";
import type { Session } from "@/auth/session";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/DropdownMenu";
import { buttonClasses } from "@/components/ui/ui";
import { initials, resolveRoleSummary } from "@/lib/persona";

export function SessionMenu({
  session,
  signOutAction,
  oidcMode = false,
}: {
  session: Session | null;
  signOutAction: () => Promise<void>;
  oidcMode?: boolean;
}) {
  const t = useTranslations("signin");
  const ui = useTranslations("ui");
  const pathname = usePathname();
  const onSignInPage = pathname === "/signin" || pathname?.startsWith("/signin/");
  const signInHref =
    pathname && !onSignInPage
      ? `/signin?next=${encodeURIComponent(pathname)}`
      : "/signin";

  if (session === null) {
    if (onSignInPage) return null;
    return (
      <Link
        href={signInHref}
        className={buttonClasses("secondary", "md", "no-underline")}
      >
        {oidcMode ? t("linkOidc") : t("link")}
      </Link>
    );
  }

  const roleLabel = resolveRoleSummary(session, (key) => t(key));

  return (
    <div className="flex items-center gap-2">
      {!oidcMode && (
        <span className="inline-flex items-center rounded border border-warn-edge bg-warn-soft px-1.5 py-0.5 text-[11px] font-semibold text-warn">
          {t("demoModeBadge")}
        </span>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={ui("sessionMenuLabel", { name: session.name, role: roleLabel })}
            className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-md border border-border bg-surface px-2.5 text-xs font-medium text-ink transition-colors hover:bg-sunken"
          >
            <span
              aria-hidden="true"
              className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accent-soft text-[11px] font-bold text-accent"
            >
              {initials(session.name)}
            </span>
            <span
              title={session.name}
              className="hidden max-w-[160px] truncate font-semibold sm:inline-block"
            >
              {session.name}
            </span>
            <span
              title={roleLabel}
              className="hidden max-w-[180px] truncate rounded border border-border bg-sunken px-1.5 py-0.5 text-[11px] font-semibold text-ink-muted xl:inline-block"
            >
              {roleLabel}
            </span>
            <ChevronDown className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuLabel className="flex flex-col gap-0.5">
            <span className="text-xs font-semibold text-ink">{session.name}</span>
            <span className="text-[11px] font-normal text-ink-muted">{roleLabel}</span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={() => {
              void switchPersonaAction(pathname ?? "/");
            }}
          >
            <UserRoundCog className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{oidcMode ? ui("switchAccount") : ui("switchPersona")}</span>
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={() => {
              void signOutAction();
            }}
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("out")}</span>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
