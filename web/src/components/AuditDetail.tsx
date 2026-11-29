"use client";

import { useTranslations } from "next-intl";
import dynamic from "next/dynamic";
import { useState } from "react";

import type { AuditEntryView } from "@/api/client";
import { Button } from "@/components/ui/ui";

const AuditDetailDrawer = dynamic(
  () => import("./AuditDetailDrawer").then((m) => m.AuditDetailDrawer),
  { ssr: false },
);

/** The only client island of `/audit`: the "Detail JSON" button and its lazy-loaded drawer for one entry. */
export function AuditDetailButton({ entry }: { entry: AuditEntryView }) {
  const t = useTranslations("audit");
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button
        type="button"
        variant="quiet"
        onClick={() => setOpen(true)}
        className="min-h-6 px-2 text-[11px]"
      >
        {t("viewDetail")}
      </Button>
      {open && <AuditDetailDrawer entry={entry} open={open} onOpenChange={setOpen} />}
    </>
  );
}
