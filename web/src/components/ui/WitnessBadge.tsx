import { ShieldCheck } from "lucide-react";

export type WitnessBadgeKind = "required" | "confirmed" | "voided";

const KIND_CLASSES: Record<WitnessBadgeKind, string> = {
  required: "border-info-edge bg-info-soft text-info",
  confirmed: "border-pass-edge bg-pass-soft text-pass",
  voided: "border-warn-edge bg-warn-soft text-warn",
};

/** Shared witness status pill across Protocol, Execution, and Qualification Report views. */
export function WitnessBadge({
  kind,
  label,
  className,
}: {
  kind: WitnessBadgeKind;
  label: string;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${KIND_CLASSES[kind]} ${className ?? ""}`.trim()}
    >
      <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
