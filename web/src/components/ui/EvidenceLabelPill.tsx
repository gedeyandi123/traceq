import type { ReactNode } from "react";

export type EvidenceLabelKind = "devOnly" | "notReviewed" | "awaitingPractitioner";

const KIND_CLASSES: Record<EvidenceLabelKind, string> = {
  devOnly: "border-warn-edge bg-warn-soft text-warn",
  notReviewed: "border-warn-edge bg-warn-soft text-warn",
  awaitingPractitioner: "border-info-edge bg-info-soft text-info",
};

export type EvidenceLabelVariant = "pill" | "notice";

const VARIANT_CLASSES: Record<EvidenceLabelVariant, string> = {
  pill: "inline-flex max-w-full items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-normal break-words",
  notice:
    "block w-full max-w-full rounded-md border px-3 py-1.5 text-xs leading-snug font-medium whitespace-normal break-words",
};

/** Server-safe evidence label matching `docs/DESIGN.md §4a` (`pill` tag or multi-line `notice` strip). */
export function EvidenceLabelPill({
  kind,
  variant = "pill",
  children,
  className,
}: {
  kind: EvidenceLabelKind;
  variant?: EvidenceLabelVariant;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span className={`${VARIANT_CLASSES[variant]} ${KIND_CLASSES[kind]} ${className ?? ""}`.trim()}>
      {children}
    </span>
  );
}
