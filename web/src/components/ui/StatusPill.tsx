import type { ReactNode } from "react";

export type StatusPillTone = "neutral" | "accent" | "pass" | "warn" | "fail" | "info";
export type StatusPillSize = "xs" | "sm";

const PILL_TONES: Record<StatusPillTone, string> = {
  neutral: "border-border-strong bg-sunken text-ink-muted",
  accent: "border-accent/30 bg-accent-soft text-accent",
  pass: "border-pass-edge bg-pass-soft text-pass",
  warn: "border-warn-edge bg-warn-soft text-warn",
  fail: "border-fail-edge bg-fail-soft text-fail",
  info: "border-info-edge bg-info-soft text-info",
};

const PILL_SIZES: Record<StatusPillSize, string> = {
  xs: "px-2 py-0.5 text-[11px]",
  sm: "px-2.5 py-0.5 text-xs",
};

/** High-signal semantic status pill (`>= 11px` floor, paired with leading icon when possible). */
export function StatusPill({
  tone = "neutral",
  size = "xs",
  icon,
  title,
  className,
  children,
}: {
  tone?: StatusPillTone;
  size?: StatusPillSize;
  icon?: ReactNode;
  title?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border font-semibold whitespace-nowrap ${PILL_SIZES[size]} ${PILL_TONES[tone]} ${className ?? ""}`.trim()}
    >
      {icon}
      <span>{children}</span>
    </span>
  );
}

export type SubtleTagTone = "neutral" | "info" | "warn" | "accent";

const TAG_TONES: Record<SubtleTagTone, string> = {
  neutral: "border-border bg-sunken/70 text-ink-muted",
  info: "border-info-edge/70 bg-info-soft/70 text-info",
  warn: "border-warn-edge/70 bg-warn-soft/70 text-warn",
  accent: "border-accent/25 bg-accent-soft text-accent",
};

/** Calm low-noise tag (`>= 11px` floor) for passive metadata and GMP attributes. */
export function SubtleTag({
  tone = "neutral",
  icon,
  title,
  className,
  children,
}: {
  tone?: SubtleTagTone;
  icon?: ReactNode;
  title?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap ${TAG_TONES[tone]} ${className ?? ""}`.trim()}
    >
      {icon}
      <span>{children}</span>
    </span>
  );
}
