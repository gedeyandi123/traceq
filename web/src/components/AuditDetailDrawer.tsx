"use client";

import { useTranslations } from "next-intl";

import type { AuditEntryView } from "@/api/client";
import { localizeAuditAction, localizeAuditRecordType } from "@/components/auditLabels";
import { formatWhen } from "@/components/formatWhen";
import { CopyHashButton } from "@/components/ui/CopyHashButton";
import { Drawer } from "@/components/ui/Drawer";

function formatJsonBlock(value: unknown): string {
  if (value === null || value === undefined) return "null";
  return JSON.stringify(value, null, 2);
}

export function AuditDetailDrawer({
  entry,
  open,
  onOpenChange,
}: {
  entry: AuditEntryView;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("audit");
  const ui = useTranslations("ui");

  const localizedAction = localizeAuditAction(t, entry.action);
  const localizedRecordType = localizeAuditRecordType(t, entry.record_type);

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title={t("detailTitle", { id: entry.id })}
      description={`${localizedAction} · ${localizedRecordType} (${entry.record_id})`}
      size="wide"
    >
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
            <dd className="mt-0.5 text-ink">
              <div className="font-semibold">{localizedAction}</div>
              {localizedAction !== entry.action && (
                <div className="font-mono text-[11px] text-ink-muted">{entry.action}</div>
              )}
            </dd>
          </div>
          <div>
            <dt className="font-semibold text-ink-muted">{t("detailFields.target")}</dt>
            <dd className="mt-0.5 text-ink tabular-nums">
              <div className="font-semibold">
                {localizedRecordType} · <span className="font-mono">{entry.record_id}</span>
              </div>
              {localizedRecordType !== entry.record_type && (
                <div className="font-mono text-[11px] text-ink-muted">{entry.record_type}</div>
              )}
            </dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="font-semibold text-ink-muted">{t("detailFields.reason")}</dt>
            <dd className="mt-0.5 text-ink">{entry.reason ?? t("noReason")}</dd>
          </div>
          <div>
            <dt className="font-semibold text-ink-muted">{t("detailFields.chainSeq")}</dt>
            <dd className="mt-0.5 font-mono text-ink tabular-nums">
              #{entry.chain_seq} · v{entry.hash_scheme_version}
            </dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="font-semibold text-ink-muted">{t("detailFields.entryHash")}</dt>
            <dd className="mt-1 flex flex-wrap items-center gap-2">
              <code className="rounded bg-sunken px-1.5 py-0.5 font-mono text-[11px] break-all text-ink tabular-nums">
                {entry.entry_hash}
              </code>
              <CopyHashButton
                value={entry.entry_hash}
                copyLabel={ui("copyHash")}
                copiedLabel={ui("copied")}
                className="h-6 px-2 text-[11px]"
              />
            </dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="font-semibold text-ink-muted">{t("detailFields.prevHash")}</dt>
            <dd className="mt-1 flex flex-wrap items-center gap-2">
              <code className="rounded bg-sunken px-1.5 py-0.5 font-mono text-[11px] break-all text-ink tabular-nums">
                {entry.prev_hash}
              </code>
              <CopyHashButton
                value={entry.prev_hash}
                copyLabel={ui("copyHash")}
                copiedLabel={ui("copied")}
                className="h-6 px-2 text-[11px]"
              />
            </dd>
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
    </Drawer>
  );
}
