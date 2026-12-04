"use client";

import {
  ArchiveX,
  ArrowUpRight,
  Award,
  BarChart3,
  ClipboardCheck,
  FileSearch,
  FileWarning,
  FolderOpen,
  History,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  PlayCircle,
  ScrollText,
  Table2,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useSelectedLayoutSegment } from "next/navigation";
import { Dialog } from "radix-ui";

import type { ExecutionView, ProtocolView, RoundStatus, RunSummary } from "@/api/client";
import { BrandMark } from "@/components/BrandMark";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/Tooltip";

const ROUND_PILL_STYLE: Record<RoundStatus, string> = {
  open: "border-info-edge bg-info-soft text-info",
  returned_for_revision: "border-warn-edge bg-warn-soft text-warn",
  ready_for_protocol: "border-pass-edge bg-pass-soft text-pass",
};

const PROTOCOL_PILL_STYLE: Record<ProtocolView["status"], string> = {
  draft: "border-warn-edge bg-warn-soft text-warn",
  submitted: "border-info-edge bg-info-soft text-info",
  approved: "border-pass-edge bg-pass-soft text-pass",
  withdrawn: "border-border-strong bg-sunken text-ink-muted",
};

const EXECUTION_PILL_STYLE: Record<ExecutionView["status"], string> = {
  in_progress: "border-info-edge bg-info-soft text-info",
  completed: "border-pass-edge bg-pass-soft text-pass",
};

export type RunNavKey =
  | "documents"
  | "matrix"
  | "findings"
  | "draft"
  | "rounds"
  | "protocol"
  | "execution"
  | "report"
  | "leftOut"
  | "eval"
  | "runs"
  | "audit";

export type RunSidebarBadges = {
  matrix?: number;
  findings?: number;
  draft?: number;
  roundBadge?: { roundNumber: number; status: RoundStatus } | null;
  executionStatus?: ExecutionView["status"] | null;
  openDeviations?: number;
  submittedDeviations?: number;
};

const SEGMENT_TO_KEY: Record<string, RunNavKey> = {
  findings: "findings",
  draft: "draft",
  rounds: "rounds",
  protocol: "protocol",
  execution: "execution",
  report: "report",
  "left-out": "leftOut",
  eval: "eval",
};

type NavItem = {
  key: RunNavKey;
  href: string;
  label: string;
  icon: typeof Table2;
  badge?: number;
  draftOptional?: boolean;
  stageUnready?: boolean;
  leavesRunContext?: boolean;
  roundBadge?: { roundNumber: number; status: RoundStatus } | null;
  protocolStatus?: ProtocolView["status"] | null;
  executionStatus?: ExecutionView["status"] | null;
  openDeviations?: number;
  submittedDeviations?: number;
};

function SidebarNavList({
  run,
  badges,
  protocolStatus,
  collapsed,
  autoCollapsedForDrawer = false,
  onNavigate,
}: {
  run: RunSummary;
  badges?: RunSidebarBadges;
  protocolStatus?: ProtocolView["status"] | null;
  collapsed: boolean;
  autoCollapsedForDrawer?: boolean;
  onNavigate?: () => void;
}) {
  const t = useTranslations("runHeader");
  const ui = useTranslations("ui");
  const segment = useSelectedLayoutSegment();
  const activeKey: RunNavKey = (segment ? SEGMENT_TO_KEY[segment] : undefined) ?? "matrix";
  const base = `/runs/${encodeURIComponent(run.run_id)}`;

  const workflowItems: NavItem[] = [
    { key: "matrix", href: base, label: t("matrixTriage"), icon: Table2, badge: badges?.matrix },
    {
      key: "findings",
      href: `${base}/findings`,
      label: t("findings"),
      icon: FileWarning,
      badge: badges?.findings,
    },
    {
      key: "draft",
      href: `${base}/draft`,
      label: t("draft"),
      icon: FileSearch,
      badge: run.review_package ? badges?.draft : undefined,
      draftOptional: !run.review_package,
    },
    {
      key: "rounds",
      href: `${base}/rounds`,
      label: t("rounds"),
      icon: Layers,
      roundBadge: badges?.roundBadge,
    },
    {
      key: "protocol",
      href: `${base}/protocol`,
      label: t("protocolShort"),
      icon: ClipboardCheck,
      protocolStatus,
    },
    {
      key: "execution",
      href: `${base}/execution`,
      label: t("executionDeviation"),
      icon: PlayCircle,
      executionStatus: badges?.executionStatus,
      openDeviations: badges?.openDeviations,
      submittedDeviations: badges?.submittedDeviations,
      stageUnready: !badges?.executionStatus && protocolStatus !== "approved",
    },
    {
      key: "report",
      href: `${base}/report`,
      label: t("report"),
      icon: Award,
      stageUnready: badges?.executionStatus !== "completed",
    },
  ];

  const diagnosticItems: NavItem[] = [
    { key: "leftOut", href: `${base}/left-out`, label: t("leftOut"), icon: ArchiveX },
    { key: "eval", href: `${base}/eval`, label: t("eval"), icon: BarChart3 },
  ];

  const globalItems: NavItem[] = [
    {
      key: "documents",
      href: `/equipment/${encodeURIComponent(run.equipment)}/documents`,
      label: t("documents"),
      icon: FolderOpen,
      leavesRunContext: true,
    },
    {
      key: "runs",
      href: "/runs",
      label: t("runHistory"),
      icon: History,
      leavesRunContext: true,
    },
    {
      key: "audit",
      href: "/audit",
      label: t("auditTrail"),
      icon: ScrollText,
      leavesRunContext: true,
    },
  ];

  const renderLink = (item: NavItem) => {
    const Icon = item.icon;
    const isActive = item.key === activeKey;
    const hasBadge = item.badge !== undefined && item.badge > 0;
    const hasOpenDeviations = item.openDeviations !== undefined && item.openDeviations > 0;
    const hasSubmittedDeviations =
      item.submittedDeviations !== undefined && item.submittedDeviations > 0;
    const badgeLabel = hasBadge ? ui("undecidedCount", { count: item.badge ?? 0 }) : undefined;
    const roundFullLabel = item.roundBadge
      ? `R${item.roundBadge.roundNumber} · ${ui(`roundStatuses.${item.roundBadge.status}`)}`
      : undefined;
    const protocolLabel = item.protocolStatus
      ? ui(`protocolStatuses.${item.protocolStatus}`)
      : undefined;
    const protocolFullLabel = item.protocolStatus
      ? ui(`protocolStatusesFull.${item.protocolStatus}`)
      : undefined;
    const executionFullLabel = item.executionStatus
      ? ui(`executionStatuses.${item.executionStatus}`)
      : undefined;
    const executionShortLabel = item.executionStatus
      ? ui(`executionStatusesShort.${item.executionStatus}`)
      : undefined;
    const openDeviationsLabel = hasOpenDeviations
      ? ui("openDeviationsCount", { count: item.openDeviations ?? 0 })
      : undefined;
    const submittedDeviationsLabel = hasSubmittedDeviations
      ? ui("submittedDeviationsCount", { count: item.submittedDeviations ?? 0 })
      : undefined;

    const statusParts: string[] = [];
    if (item.draftOptional) statusParts.push(ui("optionalPill"));
    if (roundFullLabel) statusParts.push(roundFullLabel);
    if (protocolFullLabel) statusParts.push(protocolFullLabel);
    if (executionFullLabel) statusParts.push(executionFullLabel);
    if (openDeviationsLabel) statusParts.push(openDeviationsLabel);
    if (submittedDeviationsLabel) statusParts.push(submittedDeviationsLabel);

    const collapsedAriaLabel = hasBadge
      ? `${item.label} (${badgeLabel})`
      : statusParts.length > 0
        ? `${item.label} (${statusParts.join(", ")})`
        : item.label;

    const labelWithCue = item.leavesRunContext ? `${item.label} ↗` : item.label;
    const collapsedTooltip = hasBadge
      ? `${labelWithCue} (${item.badge})`
      : statusParts.length > 0
        ? `${labelWithCue} · ${statusParts.join(" · ")}`
        : labelWithCue;

    const responsiveAuto = !collapsed && autoCollapsedForDrawer;
    const hideInRailClass = responsiveAuto ? "sr-only 2xl:not-sr-only" : "";
    const hidePillInRailClass = responsiveAuto ? "hidden 2xl:inline-flex" : "inline-flex";
    const isCalm = !isActive && Boolean(item.draftOptional || item.stageUnready);
    const stageState = item.draftOptional
      ? "optional"
      : item.stageUnready
        ? "unready"
        : undefined;

    const linkEl = (
      <Link
        key={item.key}
        href={item.href}
        aria-current={isActive ? "page" : undefined}
        aria-label={collapsed ? collapsedAriaLabel : undefined}
        title={!collapsed && item.leavesRunContext ? t("leavesRunContextHint", { label: item.label }) : undefined}
        data-stage-state={stageState}
        onClick={onNavigate}
        className={`group relative flex items-center gap-2 rounded-md px-2.5 py-2 text-xs no-underline transition-colors ${
          isActive
            ? "bg-surface font-semibold text-accent shadow-xs ring-1 ring-border"
            : isCalm
              ? "font-normal text-ink-muted hover:bg-sunken/70 hover:text-ink"
              : "font-medium text-ink-muted hover:bg-sunken hover:text-ink"
        } ${
          collapsed
            ? "justify-center px-0"
            : responsiveAuto
              ? "justify-center px-0 2xl:justify-start 2xl:px-2.5"
              : ""
        }`}
      >
        <Icon
          className={`h-4 w-4 shrink-0 ${isActive ? "text-accent" : "text-ink-muted group-hover:text-ink"}`}
          aria-hidden="true"
        />
        {(collapsed || responsiveAuto) && hasOpenDeviations && (
          <span
            aria-label={openDeviationsLabel}
            className={`absolute top-1.5 right-2 h-2 w-2 rounded-full bg-fail ${
              responsiveAuto ? "2xl:hidden" : ""
            }`}
          />
        )}
        {(collapsed || responsiveAuto) && !hasOpenDeviations && hasSubmittedDeviations && (
          <span
            aria-label={submittedDeviationsLabel}
            className={`absolute top-1.5 right-2 h-2 w-2 rounded-full bg-info ${
              responsiveAuto ? "2xl:hidden" : ""
            }`}
          />
        )}
        {(collapsed || responsiveAuto) &&
          !hasOpenDeviations &&
          !hasSubmittedDeviations &&
          hasBadge && (
            <span
              aria-label={badgeLabel}
              className={`absolute top-1.5 right-2 h-2 w-2 rounded-full bg-accent ${
                responsiveAuto ? "2xl:hidden" : ""
              }`}
            />
          )}
        {!collapsed && (
          <span className={`min-w-0 flex-1 truncate ${hideInRailClass}`}>{item.label}</span>
        )}
        {!collapsed && hasBadge && (
          <span
            title={badgeLabel}
            aria-label={badgeLabel}
            className={`${hidePillInRailClass} min-w-5 shrink-0 items-center justify-center rounded-full bg-sunken px-1.5 py-0.5 text-[11px] font-semibold text-ink tabular-nums`}
          >
            {item.badge}
          </span>
        )}
        {!collapsed && item.draftOptional && (
          <span
            title={t("draftOptionalTitle")}
            aria-label={t("draftOptionalTitle")}
            className={`${hidePillInRailClass} shrink-0 items-center rounded-full border border-border bg-sunken/70 px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap text-ink-muted`}
          >
            {ui("optionalPill")}
          </span>
        )}
        {!collapsed && item.roundBadge && (
          <span
            title={roundFullLabel}
            aria-label={roundFullLabel}
            className={`${hidePillInRailClass} shrink-0 items-center rounded-full border px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap tabular-nums ${ROUND_PILL_STYLE[item.roundBadge.status]}`}
          >
            {`R${item.roundBadge.roundNumber}`}
          </span>
        )}
        {!collapsed && item.protocolStatus && (
          <span
            title={protocolFullLabel}
            aria-label={protocolFullLabel}
            className={`${hidePillInRailClass} shrink-0 items-center rounded-full border px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap ${PROTOCOL_PILL_STYLE[item.protocolStatus]}`}
          >
            {protocolLabel}
          </span>
        )}
        {!collapsed && item.executionStatus && (
          <span
            title={executionFullLabel}
            aria-label={executionFullLabel}
            className={`${hidePillInRailClass} shrink-0 items-center rounded-full border px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap ${EXECUTION_PILL_STYLE[item.executionStatus]}`}
          >
            {executionShortLabel}
          </span>
        )}
        {!collapsed && hasOpenDeviations && (
          <span
            title={openDeviationsLabel}
            aria-label={openDeviationsLabel}
            className={`${hidePillInRailClass} min-w-5 shrink-0 items-center justify-center rounded-full border border-fail-edge bg-fail-soft px-1.5 py-0.5 text-[11px] font-semibold text-fail tabular-nums`}
          >
            {item.openDeviations}
          </span>
        )}
        {!collapsed && hasSubmittedDeviations && (
          <span
            title={submittedDeviationsLabel}
            aria-label={submittedDeviationsLabel}
            className={`${hidePillInRailClass} min-w-5 shrink-0 items-center justify-center rounded-full border border-info-edge bg-info-soft px-1.5 py-0.5 text-[11px] font-semibold text-info tabular-nums`}
          >
            {item.submittedDeviations}
          </span>
        )}
        {!collapsed && item.leavesRunContext && (
          <ArrowUpRight
            className={`${hidePillInRailClass} h-3.5 w-3.5 shrink-0 text-ink-muted group-hover:text-ink`}
            aria-hidden="true"
          />
        )}
      </Link>
    );

    if (collapsed || autoCollapsedForDrawer) {
      return (
        <Tooltip key={item.key}>
          <TooltipTrigger asChild>{linkEl}</TooltipTrigger>
          <TooltipContent side="right" className={responsiveAuto ? "2xl:hidden" : undefined}>
            {collapsedTooltip}
          </TooltipContent>
        </Tooltip>
      );
    }
    return linkEl;
  };

  const groupHeadingClass = `px-2.5 pb-1 text-[11px] font-semibold tracking-wide text-ink-muted uppercase ${
    autoCollapsedForDrawer ? "hidden 2xl:block" : ""
  }`;

  return (
    <nav aria-label={t("tabs")} className="flex flex-1 flex-col gap-4 overflow-y-auto px-2.5 py-3">
      <div className="flex flex-col gap-1">
        {!collapsed && <div className={groupHeadingClass}>{t("alurKualifikasi")}</div>}
        {workflowItems.map(renderLink)}
      </div>

      <div className="flex flex-col gap-1 border-t border-border pt-3">
        {!collapsed && <div className={groupHeadingClass}>{t("diagnostikAnalisis")}</div>}
        {diagnosticItems.map(renderLink)}
      </div>

      <div className="flex flex-col gap-1 border-t border-border pt-3">
        {!collapsed && <div className={groupHeadingClass}>{t("tautanGlobal")}</div>}
        {globalItems.map(renderLink)}
      </div>
    </nav>
  );
}

export function RunSidebar({
  run,
  badges,
  protocolStatus,
  collapsed,
  autoCollapsedForDrawer,
  onToggleCollapse,
  mobileOpen,
  onMobileOpenChange,
}: {
  run: RunSummary;
  badges?: RunSidebarBadges;
  protocolStatus?: ProtocolView["status"] | null;
  collapsed: boolean;
  autoCollapsedForDrawer: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onMobileOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("runHeader");
  const app = useTranslations("app");
  const ui = useTranslations("ui");
  const responsiveAuto = autoCollapsedForDrawer && !collapsed;

  const widthClass = collapsed
    ? "w-14"
    : responsiveAuto
      ? "lg:w-14 2xl:w-64"
      : "w-64";

  return (
    <>
      <aside
        className={`hidden shrink-0 flex-col overflow-x-hidden border-r border-border bg-canvas transition-[width] duration-150 motion-reduce:transition-none lg:sticky lg:top-0 lg:flex lg:h-screen ${widthClass}`}
      >
        <div
          className={`flex h-12 shrink-0 items-center border-b border-border px-3 ${
            collapsed
              ? "justify-center"
              : responsiveAuto
                ? "justify-center 2xl:justify-between"
                : "justify-between"
          }`}
        >
          {!collapsed && (
            <Link
              href="/"
              className={`min-w-0 items-center gap-2 text-sm font-bold text-ink no-underline hover:text-accent ${
                responsiveAuto ? "hidden 2xl:inline-flex" : "inline-flex"
              }`}
            >
              <BrandMark />
              <span className="truncate">{app("title")}</span>
            </Link>
          )}
          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={collapsed ? t("expandSidebar") : t("collapseSidebar")}
            className="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-md border border-border bg-surface text-ink-muted hover:bg-sunken hover:text-ink"
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>

        <SidebarNavList
          run={run}
          badges={badges}
          protocolStatus={protocolStatus}
          collapsed={collapsed}
          autoCollapsedForDrawer={autoCollapsedForDrawer}
        />
      </aside>

      <Dialog.Root open={mobileOpen} onOpenChange={onMobileOpenChange}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-ink/25 backdrop-blur-[1px] lg:hidden" />
          <Dialog.Content className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col border-r border-border bg-canvas text-ink shadow-2xl outline-none lg:hidden">
            <div className="flex h-12 shrink-0 items-center justify-between border-b border-border px-4">
              <Dialog.Title className="m-0 text-sm font-bold text-ink">
                <Link
                  href="/"
                  onClick={() => onMobileOpenChange(false)}
                  className="inline-flex items-center gap-2 text-ink no-underline hover:text-accent"
                >
                  <BrandMark />
                  <span>{app("title")}</span>
                </Link>
              </Dialog.Title>
              <Dialog.Description className="sr-only">{t("tabs")}</Dialog.Description>
              <Dialog.Close asChild>
                <button
                  type="button"
                  aria-label={ui("closePanel")}
                  className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-md border border-border bg-surface text-ink-muted hover:bg-sunken hover:text-ink"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </Dialog.Close>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-border bg-surface px-3 py-2 text-xs">
              <Link
                href="/"
                onClick={() => onMobileOpenChange(false)}
                className="inline-flex items-center rounded-md border border-border bg-canvas px-2.5 py-1 font-medium text-ink no-underline transition-colors hover:bg-sunken hover:text-accent"
              >
                {t("equipmentRegistry")}
              </Link>
            </div>
            <SidebarNavList
              run={run}
              badges={badges}
              protocolStatus={protocolStatus}
              collapsed={false}
              onNavigate={() => onMobileOpenChange(false)}
            />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
