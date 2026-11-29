"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

import type { AuditEntryView } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { Drawer } from "@/components/ui/Drawer";
import { Button } from "@/components/ui/ui";

function formatJsonBlock(value: unknown): string {
  if (value === null || value === undefined) return "null";
  return JSON.stringify(value, null, 2);
}

/** The only client island of `/audit`: the "Detail JSON" button and its drawer for one entry. */
export function AuditDetailButton({ entry: row }: { entry: AuditEntryView }) {
  const t = useTranslations("audit");
  const [open, setOpen] = useState(false);
  const entry = row;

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
      <Drawer
        open={open}
        onOpenChange={setOpen}
        title={t("detailTitle", { id: entry.id })}
        description={`${entry.action} · ${entry.record_type} (${entry.record_id})`}
        size="wide"
      >
        {entry && (
          <div className="space-y-4">
            <dl className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-canvas p-3.5 text-xs sm:grid-cols-2">
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.when")}</dt>
                <dd className="mt-0.5 text-ink tabular-nums">
                  <div>{formatWhen(t, entry.at)}</div>
                  <div className="font-mono text-[11px] text-ink-muted">{entry.at}</div>
                </dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.actor")}</dt>
                <dd className="mt-0.5 font-semibold text-ink">{entry.actor.name}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.subject")}</dt>
                <dd className="mt-0.5 font-mono text-ink">{entry.actor.subject}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.issuer")}</dt>
                <dd className="mt-0.5 font-mono break-all text-ink">{entry.actor.issuer}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.action")}</dt>
                <dd className="mt-0.5 font-mono text-ink">{entry.action}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.target")}</dt>
                <dd className="mt-0.5 font-mono text-ink tabular-nums">
                  {entry.record_type} · {entry.record_id}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="font-semibold text-ink-muted">{t("detailFields.reason")}</dt>
                <dd className="mt-0.5 text-ink">{entry.reason ?? t("noReason")}</dd>
              </div>
            </dl>

            <div className="space-y-1.5">
              <h3 className="m-0 text-xs font-semibold text-ink-muted">
                {t("detailFields.oldValue")}
              </h3>
              <pre className="m-0 overflow-x-auto rounded-md border border-border bg-sunken p-3 font-mono text-xs text-ink">
                {formatJsonBlock(entry.old_value)}
              </pre>
            </div>

            <div className="space-y-1.5">
              <h3 className="m-0 text-xs font-semibold text-ink-muted">
                {t("detailFields.newValue")}
              </h3>
              <pre className="m-0 overflow-x-auto rounded-md border border-border bg-sunken p-3 font-mono text-xs text-ink">
                {formatJsonBlock(entry.new_value)}
              </pre>
            </div>
          </div>
        )}
      </Drawer>
    </>
  );
}
