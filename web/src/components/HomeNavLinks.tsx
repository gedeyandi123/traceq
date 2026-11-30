"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

type HomeNavItem = {
  href: "/" | "/runs" | "/audit";
  label: string;
};

function isActivePath(pathname: string | null, href: HomeNavItem["href"]): boolean {
  if (!pathname) return false;
  if (href === "/") {
    return pathname === "/" || pathname === "/equipment" || pathname.startsWith("/equipment/");
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** Thin client island for `(home)` navigation links with `aria-current="page"` highlighting. */
export function HomeNavLinks({
  ariaLabel,
  equipmentLabel,
  runsLabel,
  auditLabel,
  className,
}: {
  ariaLabel: string;
  equipmentLabel: string;
  runsLabel: string;
  auditLabel: string;
  className?: string;
}) {
  const pathname = usePathname();
  const items: HomeNavItem[] = [
    { href: "/", label: equipmentLabel },
    { href: "/runs", label: runsLabel },
    { href: "/audit", label: auditLabel },
  ];

  return (
    <nav aria-label={ariaLabel} className={className}>
      {items.map((item) => {
        const active = isActivePath(pathname, item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={`shrink-0 rounded-md px-2.5 py-1 text-xs whitespace-nowrap no-underline transition-colors ${
              active
                ? "bg-accent-soft font-semibold text-accent"
                : "font-medium text-ink-muted hover:bg-sunken hover:text-ink"
            }`}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
