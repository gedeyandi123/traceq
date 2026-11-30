import { getTranslations } from "next-intl/server";
import Link from "next/link";
import type { ReactNode } from "react";

import { BrandMark } from "@/components/BrandMark";
import { HomeNavLinks } from "@/components/HomeNavLinks";
import { SessionBar } from "@/components/SessionBar";

/** Compact entry layout for `/`, `/runs`, `/equipment`, `/audit`, and `/signin` (zero double header with `(run)`). */
export default async function HomeLayout({ children }: { children: ReactNode }) {
  const t = await getTranslations("app");
  const nav = await getTranslations("homeNav");
  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="sticky top-0 z-30 border-b border-border bg-surface">
        <div className="mx-auto flex max-w-[1280px] flex-wrap items-center justify-between sm:h-12 sm:flex-nowrap sm:gap-4 sm:px-6">
          <div className="order-1 flex h-12 shrink-0 items-center gap-3 pl-4 sm:h-auto sm:pl-0">
            <Link
              href="/"
              className="inline-flex shrink-0 items-center gap-2 text-sm font-bold text-ink no-underline hover:text-accent"
            >
              <BrandMark />
              <span>{t("title")}</span>
            </Link>
            <span className="hidden truncate border-l border-border pl-3 text-xs text-ink-muted xl:inline">
              {t("tagline")}
            </span>
          </div>
          <HomeNavLinks
            ariaLabel={nav("ariaLabel")}
            equipmentLabel={nav("equipment")}
            runsLabel={nav("runs")}
            auditLabel={nav("audit")}
            className="order-3 flex w-full items-center gap-1 border-t border-border bg-surface px-4 py-1.5 sm:order-2 sm:mr-auto sm:w-auto sm:border-t-0 sm:border-l sm:bg-transparent sm:px-0 sm:py-0 sm:pl-3"
          />
          <div className="order-2 flex h-12 shrink-0 items-center pr-4 sm:order-3 sm:h-auto sm:pr-0">
            <SessionBar />
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[1280px] flex-1 px-4 py-6 sm:px-6">{children}</main>
    </div>
  );
}
