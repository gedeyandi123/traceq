import type { ButtonHTMLAttributes, ReactNode, TableHTMLAttributes } from "react";

import type { CoverageClass } from "@/api/client";

// Shared UI primitives (spec #135, ADR 0014). Server-safe: no client state.

/** A Coverage class, or `none` when the system proposed no class. */
export type CoverageKey = CoverageClass | "none";

export type ButtonVariant = "primary" | "secondary" | "soft" | "quiet" | "danger";
export type ButtonSize = "sm" | "md";

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-accent border-accent text-on-accent hover:bg-accent-hover hover:border-accent-hover",
  secondary: "border-border-strong bg-surface text-ink hover:bg-sunken",
  soft: "bg-accent-soft border-accent/35 text-accent hover:bg-accent hover:border-accent hover:text-on-accent",
  quiet: "bg-transparent border-transparent text-accent hover:bg-accent-soft",
  danger: "bg-fail-soft border-fail/35 text-fail hover:bg-fail hover:border-fail hover:text-on-accent",
};

const BUTTON_SIZES: Record<ButtonSize, string> = {
  sm: "min-h-7 px-2.5 text-xs",
  md: "min-h-8 px-3 text-xs",
};

/** Shared button class helper so `<Link>` CTAs and `<Button>` share one visual contract. */
export function buttonClasses(
  variant: ButtonVariant,
  size: ButtonSize = "md",
  className?: string,
): string {
  return `inline-flex cursor-pointer items-center justify-center gap-2 rounded-md border font-semibold whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-55 ${BUTTON_SIZES[size]} ${BUTTON_VARIANTS[variant]} ${className ?? ""}`.trim();
}

/** The five button variants: `primary` for the one main action of a screen, `secondary` for a
 * neutral bordered action, `soft` for an action that repeats on every row, `quiet` for a
 * low-emphasis action, `danger` for destructive or withdrawal actions. */
export function Button({
  variant,
  size = "md",
  className,
  ...props
}: {
  variant: ButtonVariant;
  size?: ButtonSize;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button {...props} className={buttonClasses(variant, size, className)} />;
}

/** Standard screen header with `h1`, optional lead copy, and optional trailing action slot. */
export function PageHeader({
  title,
  lead,
  trailing,
  size = "home",
}: {
  title: ReactNode;
  lead?: ReactNode;
  trailing?: ReactNode;
  size?: "home" | "run";
}) {
  const titleClass =
    size === "home"
      ? "m-0 text-xl font-bold tracking-tight text-ink"
      : "m-0 text-lg font-bold text-ink";
  return (
    <div className={trailing !== undefined ? "flex flex-wrap items-start justify-between gap-3" : undefined}>
      <div className="min-w-0 flex-1">
        <h1 className={titleClass}>{title}</h1>
        {lead !== undefined && (
          <p className="mt-1 mb-0 max-w-3xl text-sm text-ink-muted">{lead}</p>
        )}
      </div>
      {trailing !== undefined && <div className="max-w-full min-w-0 shrink-0">{trailing}</div>}
    </div>
  );
}

/** The heading of a section of a screen: title, an optional count, one line of what it is.
 * The id makes it an anchor and the name of the section it heads. */
export function SectionHeading({
  id,
  title,
  count,
  note,
}: {
  id: string;
  title: string;
  count?: number;
  note?: string;
}) {
  return (
    <div className="mb-3 flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <h2 id={id} className="m-0 scroll-mt-4 text-base font-semibold text-ink">
          {title}
        </h2>
        {count !== undefined && (
          <span className="inline-grid h-5 min-w-6 place-items-center rounded-full bg-sunken px-2 text-xs font-bold text-ink-muted tabular-nums">
            {count}
          </span>
        )}
      </div>
      {note !== undefined && <p className="m-0 max-w-[80ch] text-xs text-ink-muted">{note}</p>}
    </div>
  );
}

/** How a run was made (its translated mode), as a small badge; the run list and the run
 * header share it. */
export function ModeBadge({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full border border-accent/30 bg-accent-soft px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap text-accent">
      {children}
    </span>
  );
}

/** A block that says there is nothing here, and why. Not an error. */
export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-border-strong bg-surface p-5 text-center">
      <p className="m-0 font-semibold text-ink">{title}</p>
      {children !== undefined && (
        <div className="mx-auto mt-2 max-w-[60ch] text-sm text-ink-muted">{children}</div>
      )}
    </div>
  );
}

/** Shared data-table frame with horizontal scroll on narrow screens, never the page. */
export function DataTable({
  density = "comfortable",
  hover = true,
  framed = true,
  className,
  ...props
}: {
  density?: "dense" | "comfortable";
  /** Disable default row hover background when rows manage their own state backgrounds (selected/blocking). */
  hover?: boolean;
  /** Wrap in a rounded surface card border; set `false` when already inside a bordered section card. */
  framed?: boolean;
} & TableHTMLAttributes<HTMLTableElement>) {
  const densityClass =
    density === "dense"
      ? "text-xs [&_td]:px-3 [&_td]:py-2 [&_th]:px-3 [&_th]:py-2"
      : "text-sm [&_td]:px-3 [&_td]:py-2.5 [&_th]:px-3 [&_th]:py-2.5";
  const hoverClass = hover
    ? "[&_tbody_tr:hover_td]:bg-sunken/40 [&_tbody_tr:hover_th]:bg-sunken/40"
    : "";
  const frameClass = framed
    ? "relative max-w-full overflow-x-auto rounded-lg border border-border bg-surface shadow-xs"
    : "relative max-w-full overflow-x-auto";
  return (
    <div className={frameClass}>
      <table
        {...props}
        className={`w-full border-collapse text-left ${hoverClass} [&_tbody_tr:last-child_td]:border-b-0 [&_tbody_tr:last-child_th]:border-b-0 [&_td]:border-b [&_td]:border-border [&_td]:align-top [&_th]:border-b [&_th]:border-border [&_th]:align-top [&_thead_th]:bg-sunken/70 [&_thead_th]:py-2 [&_thead_th]:text-[11px] [&_thead_th]:font-semibold [&_thead_th]:tracking-wide [&_thead_th]:whitespace-nowrap [&_thead_th]:text-ink-muted [&_thead_th]:uppercase ${densityClass} ${className ?? ""}`.trim()}
      />
    </div>
  );
}

/** Cell classes of the data table: `num` for figures (right-aligned, tabular), `id` for an
 * identifier that must not wrap. */
export const cell = {
  num: "text-right tabular-nums whitespace-nowrap",
  id: "font-semibold tabular-nums whitespace-nowrap",
} as const;
