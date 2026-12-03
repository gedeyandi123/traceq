"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

type AuditTab = {
  href: "/audit" | "/audit/access-review";
  label: string;
  isActive: (pathname: string | null) => boolean;
};

/** 2-tab sub-navigation shared across `/audit` and `/audit/access-review` (#548).
 * Keeps the top `(home)` navigation at 3 items while giving both Audit surfaces real `<Link>` tabs. */
export function AuditSubNav({
  ariaLabel,
  trailLabel,
  accessReviewLabel,
}: {
  ariaLabel: string;
  trailLabel: string;
  accessReviewLabel: string;
}) {
  const pathname = usePathname();
  const tabs: AuditTab[] = [
    {
      href: "/audit",
      label: trailLabel,
      isActive: (p) => p === "/audit",
    },
    {
      href: "/audit/access-review",
      label: accessReviewLabel,
      isActive: (p) => p === "/audit/access-review" || Boolean(p?.startsWith("/audit/access-review/")),
    },
  ];

  return (
    <nav
      aria-label={ariaLabel}
      className="flex flex-wrap items-center gap-1.5 border-b border-border pb-2.5"
    >
      {tabs.map((tab) => {
        const active = tab.isActive(pathname);
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={active ? "page" : undefined}
            className={`inline-flex min-h-8 items-center rounded-md border px-3 py-1 text-xs whitespace-nowrap no-underline transition-colors ${
              active
                ? "border-accent/30 bg-accent-soft font-semibold text-accent"
                : "border-transparent font-medium text-ink-muted hover:bg-sunken hover:text-ink"
            }`}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
