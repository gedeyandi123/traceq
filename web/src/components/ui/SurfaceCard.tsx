import type { HTMLAttributes, ReactNode } from "react";

export type SurfaceCardTone = "default" | "sunken" | "accent";
export type SurfaceCardPadding = "none" | "sm" | "md";

const TONE_CLASSES: Record<SurfaceCardTone, string> = {
  default: "border-border bg-surface shadow-xs",
  sunken: "border-border bg-sunken/70",
  accent: "border-accent/30 bg-accent-soft/50",
};

const PADDING_CLASSES: Record<SurfaceCardPadding, string> = {
  none: "",
  sm: "p-3",
  md: "p-4",
};

/** Server-safe surface container matching `docs/DESIGN.md` three-tier layering. */
export function SurfaceCard({
  tone = "default",
  padding = "md",
  as: Tag = "div",
  className,
  children,
  ...props
}: {
  tone?: SurfaceCardTone;
  padding?: SurfaceCardPadding;
  as?: "div" | "section" | "article";
  children: ReactNode;
} & HTMLAttributes<HTMLElement>) {
  return (
    <Tag
      {...props}
      className={`min-w-0 rounded-lg border ${TONE_CLASSES[tone]} ${PADDING_CLASSES[padding]} ${className ?? ""}`.trim()}
    >
      {children}
    </Tag>
  );
}
