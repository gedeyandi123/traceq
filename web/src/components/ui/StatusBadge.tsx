"use client";

import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  CircleDashed,
  Clock,
  HelpCircle,
  MapPin,
  Pencil,
  RotateCcw,
  Send,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { useTranslations } from "next-intl";

import type { CoverageClass, RoundStatus, Stage, TechnicalConclusion } from "@/api/client";
import { SubtleTag } from "./StatusPill";

export type CoverageBadgeKey = CoverageClass | "none";

const COVERAGE_STYLE: Record<
  CoverageBadgeKey,
  { badgeClass: string; icon: typeof CheckCircle2 }
> = {
  covered_by_vendor: {
    badgeClass: "bg-cov-covered-bg text-cov-covered-fg border-cov-covered-edge",
    icon: CheckCircle2,
  },
  partial: {
    badgeClass: "bg-cov-partial-bg text-cov-partial-fg border-cov-partial-edge",
    icon: AlertTriangle,
  },
  site_only: {
    badgeClass: "bg-cov-site-bg text-cov-site-fg border-cov-site-edge",
    icon: MapPin,
  },
  gap: {
    badgeClass: "bg-cov-gap-bg text-cov-gap-fg border-cov-gap-edge",
    icon: XCircle,
  },
  conflict: {
    badgeClass: "bg-cov-conflict-bg text-cov-conflict-fg border-cov-conflict-edge",
    icon: ShieldAlert,
  },
  none: {
    badgeClass: "bg-cov-none-bg text-cov-none-fg border-cov-none-edge",
    icon: HelpCircle,
  },
};

export function CoverageStatusIcon({
  coverage,
  className = "h-3.5 w-3.5 shrink-0",
}: {
  coverage: CoverageBadgeKey;
  className?: string;
}) {
  const Icon = COVERAGE_STYLE[coverage].icon;
  return <Icon className={className} aria-hidden="true" />;
}

export function CoverageStatusBadge({
  coverage,
  size = "sm",
}: {
  coverage: CoverageBadgeKey;
  size?: "xs" | "sm";
}) {
  const t = useTranslations("ui.coverage");
  const cfg = COVERAGE_STYLE[coverage];
  const sizing = size === "xs" ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-0.5 text-xs";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-semibold whitespace-nowrap ${sizing} ${cfg.badgeClass}`}
    >
      <CoverageStatusIcon coverage={coverage} />
      <span>{t(coverage)}</span>
    </span>
  );
}

export type DecisionStateBadgeKey =
  | "undecided"
  | "decided"
  | "changed"
  | "accepted"
  | "edited"
  | "rejected";

const DECISION_STYLE: Record<
  DecisionStateBadgeKey,
  { badgeClass: string; icon: typeof CheckCircle2 }
> = {
  undecided: {
    badgeClass: "bg-sunken text-ink-muted border-border-strong",
    icon: CircleDashed,
  },
  decided: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
  changed: {
    badgeClass: "bg-warn-soft text-warn border-warn-edge",
    icon: Clock,
  },
  accepted: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
  edited: {
    badgeClass: "bg-info-soft text-info border-info-edge",
    icon: Pencil,
  },
  rejected: {
    badgeClass: "bg-fail-soft text-fail border-fail-edge",
    icon: XCircle,
  },
};

export function DecisionStateBadge({ state }: { state: DecisionStateBadgeKey }) {
  const t = useTranslations("ui.decisionStates");
  if (state === "undecided") {
    return (
      <SubtleTag tone="neutral" icon={<CircleDashed className="h-3 w-3 shrink-0" aria-hidden="true" />}>
        {t("undecided")}
      </SubtleTag>
    );
  }
  const cfg = DECISION_STYLE[state];
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${cfg.badgeClass}`}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{t(state)}</span>
    </span>
  );
}

export type ProtocolStatusBadgeKey = "draft" | "submitted" | "approved" | "withdrawn";

const PROTOCOL_STYLE: Record<
  ProtocolStatusBadgeKey,
  { badgeClass: string; icon: typeof CheckCircle2 }
> = {
  draft: {
    badgeClass: "bg-warn-soft text-warn border-warn-edge",
    icon: Clock,
  },
  submitted: {
    badgeClass: "bg-info-soft text-info border-info-edge",
    icon: Send,
  },
  approved: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
  withdrawn: {
    badgeClass: "bg-sunken text-ink-muted border-border-strong",
    icon: Archive,
  },
};

export function ProtocolStatusBadge({
  status,
  full = false,
}: {
  status: ProtocolStatusBadgeKey;
  full?: boolean;
}) {
  const t = useTranslations(full ? "ui.protocolStatusesFull" : "ui.protocolStatuses");
  const cfg = PROTOCOL_STYLE[status];
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${cfg.badgeClass}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{t(status)}</span>
    </span>
  );
}

export type ExecutionStatusBadgeKey = "in_progress" | "completed";

const EXECUTION_STYLE: Record<
  ExecutionStatusBadgeKey,
  { badgeClass: string; icon: typeof CheckCircle2 }
> = {
  in_progress: {
    badgeClass: "bg-info-soft text-info border-info-edge",
    icon: Clock,
  },
  completed: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
};

export function ExecutionStatusBadge({ status }: { status: ExecutionStatusBadgeKey }) {
  const t = useTranslations("ui.executionStatuses");
  const cfg = EXECUTION_STYLE[status];
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${cfg.badgeClass}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{t(status)}</span>
    </span>
  );
}

export type VerdictBadgeKey = "pass" | "fail";

const VERDICT_STYLE: Record<VerdictBadgeKey, { badgeClass: string; icon: typeof CheckCircle2 }> = {
  pass: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
  fail: {
    badgeClass: "bg-fail-soft text-fail border-fail-edge",
    icon: XCircle,
  },
};

export function VerdictBadge({ verdict }: { verdict: VerdictBadgeKey }) {
  const t = useTranslations("ui.verdicts");
  const cfg = VERDICT_STYLE[verdict];
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${cfg.badgeClass}`}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{t(verdict)}</span>
    </span>
  );
}

export type DeviationStatusBadgeKey = "open" | "submitted" | "closed";

const DEVIATION_STYLE: Record<
  DeviationStatusBadgeKey,
  { badgeClass: string; icon: typeof CheckCircle2 }
> = {
  open: {
    badgeClass: "bg-fail-soft text-fail border-fail-edge",
    icon: AlertTriangle,
  },
  submitted: {
    badgeClass: "bg-info-soft text-info border-info-edge",
    icon: Send,
  },
  closed: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
};

export function DeviationStatusBadge({ status }: { status: DeviationStatusBadgeKey }) {
  const t = useTranslations("ui.deviationStatuses");
  const cfg = DEVIATION_STYLE[status];
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${cfg.badgeClass}`}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{t(status)}</span>
    </span>
  );
}

const ROUND_STYLE: Record<RoundStatus, { badgeClass: string; icon: typeof CheckCircle2 }> = {
  open: {
    badgeClass: "bg-info-soft text-info border-info-edge",
    icon: Clock,
  },
  returned_for_revision: {
    badgeClass: "bg-warn-soft text-warn border-warn-edge",
    icon: RotateCcw,
  },
  ready_for_protocol: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
};

export function RoundStatusBadge({
  status,
  roundNumber,
}: {
  status: RoundStatus;
  roundNumber?: number;
}) {
  const t = useTranslations("ui.roundStatuses");
  const cfg = ROUND_STYLE[status];
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap tabular-nums ${cfg.badgeClass}`}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>
        {roundNumber !== undefined ? `R${roundNumber} · ${t(status)}` : t(status)}
      </span>
    </span>
  );
}

const CONCLUSION_STYLE: Record<
  TechnicalConclusion,
  { badgeClass: string; icon: typeof CheckCircle2 }
> = {
  qualified: {
    badgeClass: "bg-pass-soft text-pass border-pass-edge",
    icon: CheckCircle2,
  },
  qualified_with_deviations: {
    badgeClass: "bg-warn-soft text-warn border-warn-edge",
    icon: AlertTriangle,
  },
  not_qualified: {
    badgeClass: "bg-fail-soft text-fail border-fail-edge",
    icon: XCircle,
  },
};

export function TechnicalConclusionBadge({
  conclusion,
  size = "sm",
}: {
  conclusion: TechnicalConclusion;
  size?: "xs" | "sm";
}) {
  const t = useTranslations("ui.technicalConclusions");
  const cfg = CONCLUSION_STYLE[conclusion];
  const Icon = cfg.icon;
  const sizing = size === "xs" ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-0.5 text-xs";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-semibold whitespace-nowrap ${sizing} ${cfg.badgeClass}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{t(conclusion)}</span>
    </span>
  );
}

export function StageBadge({ stage }: { stage?: Stage | null }) {
  const t = useTranslations("ui.stages");
  const label = stage === "IQ" ? t("IQ") : stage === "OQ" ? t("OQ") : t("unsplit");
  const tone = stage === "IQ" || stage === "OQ" ? "info" : "neutral";
  return <SubtleTag tone={tone}>{label}</SubtleTag>;
}
