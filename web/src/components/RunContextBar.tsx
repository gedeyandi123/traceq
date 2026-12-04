"use client";

import { ArrowRight, Check, ChevronDown, Menu } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useSelectedLayoutSegment } from "next/navigation";

import type { ExecutionView, ProtocolView, RunSummary } from "@/api/client";
import type { Session } from "@/auth/session";
import { formatWhen } from "@/components/formatWhen";
import type { RunSidebarBadges } from "@/components/RunSidebar";
import { SessionMenu } from "@/components/SessionMenu";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/DropdownMenu";
import { buttonClasses, ModeBadge } from "@/components/ui/ui";

const SWITCHABLE_SEGMENTS = new Set([
  "findings",
  "draft",
  "rounds",
  "protocol",
  "execution",
  "report",
  "left-out",
  "eval",
]);

function buildSwitchHref(targetRunId: string, segment: string | null): string {
  const base = `/runs/${encodeURIComponent(targetRunId)}`;
  return segment && SWITCHABLE_SEGMENTS.has(segment) ? `${base}/${segment}` : base;
}

export function RunContextBar({
  run,
  equipmentRuns = [],
  badges,
  protocolStatus,
  executionStatus,
  session,
  oidcMode = false,
  signOutAction,
  onOpenMobileNav,
}: {
  run: RunSummary;
  equipmentRuns?: readonly RunSummary[];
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
      ready: badges !== undefined && badges.matrix === 0,
    };
  } else if (segment === "findings") {
    const findingsReady = badges !== undefined && badges.findings === 0;
    nextAction = pkg
      ? { href: `${base}/draft`, label: t("toDraft"), ready: findingsReady }
      : badges?.roundBadge
        ? { href: `${base}/rounds`, label: t("toRounds"), ready: findingsReady }
        : { href: `${base}/protocol`, label: t("toProtocol"), ready: findingsReady };
  } else if (segment === "draft") {
    nextAction = {
      href: `${base}/rounds`,
      label: t("toRounds"),
      ready: badges !== undefined && badges.draft === 0,
    };
  } else if (segment === "rounds") {
    nextAction = {
      href: `${base}/protocol`,
      label: t("toProtocol"),
      ready: badges !== undefined && badges.roundBadge?.status === "ready_for_protocol",
    };
  } else if (segment === "protocol" && protocolStatus === "approved") {
    nextAction = { href: `${base}/execution`, label: t("toExecution"), ready: true };
  } else if (segment === "execution" && effectiveExecutionStatus === "completed") {
    nextAction = { href: `${base}/report`, label: t("toReport"), ready: true };
  }

  const pkgLabel = pkg ? `${pkg.doc_id} rev ${pkg.rev} (${pkg.package} ${pkg.version})` : null;
  const runIdentityTitle = `${run.run_id} · ${runs(run.mode)} · ${formatWhen(runs, run.created)}`;

  return (
    <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border bg-surface px-2.5 sm:gap-3 sm:px-5">
      <div className="flex min-w-0 flex-1 items-center gap-1.5 sm:gap-2.5">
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
            href="/"
            className="hidden whitespace-nowrap text-ink-muted no-underline hover:text-ink md:inline"
          >
            {t("equipmentRegistry")}
          </Link>
          <span aria-hidden="true" className="hidden whitespace-nowrap text-ink-muted md:inline">
            /
          </span>
          <span
            title={run.equipment}
            className="max-w-[88px] shrink-0 truncate font-bold whitespace-nowrap text-ink tabular-nums sm:max-w-[140px]"
          >
            {run.equipment}
          </span>
          <span aria-hidden="true" className="shrink-0 whitespace-nowrap text-ink-muted">
            /
          </span>
          {equipmentRuns.length > 1 ? (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  aria-label={t("switchRunLabel", { runId: run.run_id })}
                  title={runIdentityTitle}
                  className="inline-flex h-7 min-w-0 max-w-[160px] cursor-pointer items-center gap-1 overflow-hidden rounded-md border border-border bg-surface px-2 font-mono text-[11px] font-medium text-ink tabular-nums transition-colors hover:bg-sunken sm:max-w-[220px]"
                >
                  <span className="min-w-0 truncate">{run.run_id}</span>
                  <ChevronDown className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="max-w-[300px]">
                <DropdownMenuLabel>
                  {t("switchRunHeading", { equipment: run.equipment })}
                </DropdownMenuLabel>
                {equipmentRuns.map((item) => {
                  const isCurrent = item.run_id === run.run_id;
                  return (
                    <DropdownMenuItem key={item.run_id} asChild>
                      <Link
                        href={buildSwitchHref(item.run_id, segment)}
                        aria-current={isCurrent ? "page" : undefined}
                        className="flex w-full items-start gap-2 no-underline"
                      >
                        <Check
                          className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${
                            isCurrent ? "text-accent opacity-100" : "opacity-0"
                          }`}
                          aria-hidden="true"
                        />
                        <span className="flex min-w-0 flex-1 flex-col">
                          <span className="truncate font-mono text-xs font-semibold tabular-nums">
                            {item.run_id}
                          </span>
                          <span className="text-[11px] text-ink-muted tabular-nums">
                            {`${runs(item.mode)} · ${formatWhen(runs, item.created)}`}
                          </span>
                        </span>
                      </Link>
                    </DropdownMenuItem>
                  );
                })}
                <DropdownMenuSeparator />
                <DropdownMenuItem asChild>
                  <Link href="/runs" className="no-underline">
                    {t("viewAllRuns")}
                  </Link>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          ) : (
            <span
              title={runIdentityTitle}
              className="inline-flex min-w-0 max-w-[160px] items-center overflow-hidden rounded border border-border bg-sunken px-2 py-0.5 font-mono text-[11px] font-medium text-ink-muted tabular-nums sm:max-w-[220px]"
            >
              <span className="min-w-0 truncate">{run.run_id}</span>
            </span>
          )}
        </nav>

        <span className="hidden shrink-0 lg:inline-flex">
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
            className={buttonClasses(
              nextAction.ready ? "primary" : "soft",
              "md",
              "no-underline px-2 sm:px-3",
            )}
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
