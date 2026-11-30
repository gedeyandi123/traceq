import type { ReactNode } from "react";

export type EvidenceLabelKind = "devOnly" | "notReviewed" | "awaitingPractitioner";

const KIND_CLASSES: Record<EvidenceLabelKind, string> = {
  devOnly: "border-warn-edge bg-warn-soft text-warn",
  notReviewed: "border-warn-edge bg-warn-soft text-warn",
  awaitingPractitioner: "border-info-edge bg-info-soft text-info",
};

/** Server-safe evidence label pill matching `docs/DESIGN.md §4a` (epic #375). */
export function EvidenceLabelPill({
  kind,
  children,
  className,
}: {
  kind: EvidenceLabelKind;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold ${KIND_CLASSES[kind]} ${className ?? ""}`.trim()}
    >
      {children}
    </span>
  );
}
