import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

export type DisclosureTone = "surface" | "sunken";

const CONTAINER_TONES: Record<DisclosureTone, string> = {
  surface: "bg-surface shadow-xs",
  sunken: "bg-sunken/60",
};

/** Server-safe progressive disclosure using native `<details>`/`<summary>` without heading tags inside `<summary>`. */
export function Disclosure({
  title,
  count,
  meta,
  defaultOpen = false,
  tone = "surface",
  className,
  bodyClassName,
  children,
}: {
  title: ReactNode;
  count?: number;
  meta?: ReactNode;
  defaultOpen?: boolean;
  tone?: DisclosureTone;
  className?: string;
  bodyClassName?: string;
  children: ReactNode;
}) {
  return (
    <details
      open={defaultOpen}
      className={`group min-w-0 rounded-lg border border-border ${CONTAINER_TONES[tone]} ${className ?? ""}`.trim()}
    >
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-3.5 py-2.5 text-xs font-semibold text-ink transition-colors hover:bg-sunken/50 [&::-webkit-details-marker]:hidden">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate">{title}</span>
          {count !== undefined && (
            <span className="inline-grid h-5 min-w-6 shrink-0 place-items-center rounded-full bg-sunken px-2 text-[11px] font-bold text-ink-muted tabular-nums">
              {count}
            </span>
          )}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {meta !== undefined && (
            <span className="text-[11px] font-medium text-ink-muted tabular-nums">{meta}</span>
          )}
          <ChevronDown
            className="h-4 w-4 shrink-0 text-ink-muted transition-transform group-open:rotate-180 motion-reduce:transition-none"
            aria-hidden="true"
          />
        </span>
      </summary>
      <div className={`border-t border-border px-3.5 py-3 ${bodyClassName ?? ""}`.trim()}>
        {children}
      </div>
    </details>
  );
}
