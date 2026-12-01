"use client";

import { ArrowRight, Menu } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useSelectedLayoutSegment } from "next/navigation";

import type { ExecutionView, ProtocolView, RunSummary } from "@/api/client";
import type { Session } from "@/auth/session";
import type { RunSidebarBadges } from "@/components/RunSidebar";
import { SessionMenu } from "@/components/SessionMenu";
import { buttonClasses, ModeBadge } from "@/components/ui/ui";

export function RunContextBar({
  run,
  badges,
  protocolStatus,
  executionStatus,
  session,
  oidcMode = false,
  signOutAction,
  onOpenMobileNav,
}: {
  run: RunSummary;
  badges?: RunSidebarBadges;
  protocolStatus?: ProtocolView["status"] | null;
  executionStatus?: ExecutionView["status"] | null;
  session: Session | null;
  oidcMode?: boolean;
  signOutAction: () => Promise<void>;
  onOpenMobileNav: () => void;
}) {
  const t = useTranslations("runHeader");
  const runs = useTranslations("runs");
  const segment = useSelectedLayoutSegment();

  const base = `/runs/${encodeURIComponent(run.run_id)}`;
  const pkg = run.review_package;
  const effectiveExecutionStatus = executionStatus ?? badges?.executionStatus;

  let nextAction: { href: string; label: string; ready: boolean } | null = null;
  if (segment === null) {
    nextAction = {
      href: `${base}/findings`,
      label: t("toFindings"),
      ready: (badges?.matrix ?? 0) === 0,
    };
  } else if (segment === "findings") {
    nextAction = pkg
      ? { href: `${base}/draft`, label: t("toDraft"), ready: (badges?.findings ?? 0) === 0 }
      : { href: `${base}/rounds`, label: t("toRounds"), ready: (badges?.findings ?? 0) === 0 };
  } else if (segment === "draft") {
    nextAction = {
      href: `${base}/rounds`,
      label: t("toRounds"),
      ready: (badges?.draft ?? 0) === 0,
    };
  } else if (segment === "rounds") {
    nextAction = {
      href: `${base}/protocol`,
      label: t("toProtocol"),
      ready: badges?.roundBadge?.status === "ready_for_protocol",
    };
  } else if (segment === "protocol" && protocolStatus === "approved") {
    nextAction = { href: `${base}/execution`, label: t("toExecution"), ready: true };
  } else if (segment === "execution" && effectiveExecutionStatus === "completed") {
    nextAction = { href: `${base}/report`, label: t("toReport"), ready: true };
  }

  const pkgLabel = pkg ? `${pkg.doc_id} rev ${pkg.rev} (${pkg.package} ${pkg.version})` : null;

  return (
    <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border bg-surface px-3 sm:px-5">
      <div className="flex min-w-0 items-center gap-2.5">
        <button
          type="button"
          onClick={onOpenMobileNav}
          aria-label={t("openNav")}
          className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-md border border-border bg-surface text-ink-muted hover:bg-sunken hover:text-ink lg:hidden"
        >
          <Menu className="h-4 w-4" aria-hidden="true" />
        </button>

        <nav aria-label={t("breadcrumb")} className="flex min-w-0 items-center gap-1.5 text-xs">
          <Link
            href="/runs"
            className="hidden whitespace-nowrap text-ink-muted no-underline hover:text-ink 2xl:inline"
          >
            {t("back")}
          </Link>
          <span aria-hidden="true" className="hidden whitespace-nowrap text-ink-muted 2xl:inline">
            /
          </span>
          <Link
            href="/equipment"
            className="hidden whitespace-nowrap text-ink-muted no-underline hover:text-ink md:inline"
          >
            {t("equipmentRegistry")}
          </Link>
          <span aria-hidden="true" className="hidden whitespace-nowrap text-ink-muted md:inline">
            /
          </span>
          <span
            title={run.equipment}
            className="min-w-0 truncate font-bold whitespace-nowrap text-ink tabular-nums"
          >
            {run.equipment}
          </span>
        </nav>

        <span className="hidden shrink-0 sm:inline-flex">
          <ModeBadge>{runs(run.mode)}</ModeBadge>
        </span>

        {pkgLabel && (
          <span
            title={pkgLabel}
            className="hidden max-w-[220px] shrink-0 items-center rounded border border-border bg-sunken px-2 py-0.5 text-[11px] font-medium whitespace-nowrap text-ink-muted tabular-nums 2xl:inline-flex"
          >
            <span className="truncate">{pkgLabel}</span>
          </span>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
        {nextAction && (
          <Link
            href={nextAction.href}
            title={nextAction.label}
            className={buttonClasses(nextAction.ready ? "primary" : "soft", "md", "no-underline")}
          >
            <span>{nextAction.label}</span>
            <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          </Link>
        )}

        <SessionMenu session={session} signOutAction={signOutAction} oidcMode={oidcMode} />
      </div>
    </header>
  );
}
