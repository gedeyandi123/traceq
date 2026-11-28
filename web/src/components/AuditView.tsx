"use client";

import { useTranslations } from "next-intl";
import Link from "next/link";
import { useState } from "react";

import type { AuditEntryView, AuditTrailPage } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
import { Drawer } from "@/components/ui/Drawer";
import { FieldInput } from "@/components/ui/FormControls";
import { Button, EmptyState } from "@/components/ui/ui";

export type AuditFilters = {
  actor?: string;
  action?: string;
  record_type?: string;
  record_id?: string;
  from_at?: string;
  to_at?: string;
};

export type AuditViewState =
  | { kind: "unauthorized" }
  | { kind: "unavailable" }
  | { kind: "invalid"; filters: AuditFilters }
  | { kind: "ok"; page: AuditTrailPage; filters: AuditFilters; activeBeforeId?: number };

export function buildAuditHref(filters: AuditFilters, beforeId?: number): string {
  const params = new URLSearchParams();
  if (filters.actor) params.set("actor", filters.actor);
  if (filters.action) params.set("action", filters.action);
  if (filters.record_type) params.set("record_type", filters.record_type);
  if (filters.record_id) params.set("record_id", filters.record_id);
  if (filters.from_at) params.set("from_at", filters.from_at);
  if (filters.to_at) params.set("to_at", filters.to_at);
  if (beforeId !== undefined) params.set("before_id", String(beforeId));
  const qs = params.toString();
  return qs ? `/audit?${qs}` : "/audit";
}

function compactJson(value: unknown, maxLen = 40): string {
  if (value === null || value === undefined) return "—";
  const raw = typeof value === "string" ? value : JSON.stringify(value);
  if (raw.length <= maxLen) return raw;
  return `${raw.slice(0, maxLen - 1)}…`;
}

function summarizeChange(oldValue: unknown, newValue: unknown, fallback: string): string {
  const hasOld = oldValue !== null && oldValue !== undefined;
  const hasNew = newValue !== null && newValue !== undefined;
  if (!hasOld && !hasNew) return fallback;
  if (!hasOld) return `→ ${compactJson(newValue)}`;
  if (!hasNew) return `${compactJson(oldValue)} → —`;
  return `${compactJson(oldValue)} → ${compactJson(newValue)}`;
}

function formatJsonBlock(value: unknown): string {
  if (value === null || value === undefined) return "null";
  return JSON.stringify(value, null, 2);
}

/** Read-only Audit Trail screen (`/audit`, Issue #458). */
export function AuditView({ state }: { state: AuditViewState }) {
  const t = useTranslations("audit");
  const signin = useTranslations("signin");
  const [selected, setSelected] = useState<AuditEntryView | null>(null);

  if (state.kind === "unauthorized") {
    return (
      <Alert tone="info">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="m-0 text-info">{t("signedOutBanner")}</p>
          <Link
            href="/signin?next=/audit"
            className="inline-flex shrink-0 items-center rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent no-underline hover:bg-accent-hover"
          >
            {signin("link")}
          </Link>
        </div>
      </Alert>
    );
  }

  if (state.kind === "unavailable") {
    return <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>;
  }

  const { filters } = state;
  const filterKey = JSON.stringify(filters);

  return (
    <div className="space-y-4">
      <Alert tone="info" title={t("adrNoticeTitle")}>
        <p className="m-0 text-ink">{t("adrNotice")}</p>
      </Alert>

      <form
        key={filterKey}
        method="get"
        action="/audit"
        aria-label={t("filters.ariaLabel")}
        className="rounded-lg border border-border bg-surface p-3.5 shadow-xs"
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("filters.actor")}</span>
            <FieldInput
              type="text"
              name="actor"
              defaultValue={filters.actor ?? ""}
              placeholder={t("filters.actorPlaceholder")}
              className="w-full text-xs"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("filters.action")}</span>
            <FieldInput
              type="text"
              name="action"
              defaultValue={filters.action ?? ""}
              placeholder={t("filters.actionPlaceholder")}
              className="w-full text-xs"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("filters.recordType")}</span>
            <FieldInput
              type="text"
              name="record_type"
              defaultValue={filters.record_type ?? ""}
              placeholder={t("filters.recordTypePlaceholder")}
              className="w-full text-xs"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("filters.recordId")}</span>
            <FieldInput
              type="text"
              name="record_id"
              defaultValue={filters.record_id ?? ""}
              placeholder={t("filters.recordIdPlaceholder")}
              className="w-full text-xs"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("filters.fromAt")}</span>
            <FieldInput
              type="date"
              name="from_at"
              defaultValue={filters.from_at ?? ""}
              className="w-full text-xs"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>{t("filters.toAt")}</span>
            <FieldInput
              type="date"
              name="to_at"
              defaultValue={filters.to_at ?? ""}
              className="w-full text-xs"
            />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary">
            {t("filters.apply")}
          </Button>
          <Link
            href="/audit"
            className="inline-flex min-h-7 items-center rounded border border-border bg-surface px-3 text-xs font-semibold text-ink-muted no-underline transition-colors hover:bg-sunken hover:text-ink"
          >
            {t("filters.reset")}
          </Link>
        </div>
      </form>

      {state.kind === "invalid" && (
        <Alert tone="warn" role="alert" title={t("invalidFilterTitle")}>
          <p className="m-0 text-ink">{t("invalidFilter")}</p>
        </Alert>
      )}

      {state.kind === "ok" && state.page.items.length === 0 && (
        <EmptyState title={t("emptyTitle")}>{t("empty")}</EmptyState>
      )}

      {state.kind === "ok" && state.page.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-xs">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-sunken/70 text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                  <th scope="col" className="px-3.5 py-2.5 whitespace-nowrap">
                    {t("columns.when")}
                  </th>
                  <th scope="col" className="px-3.5 py-2.5">
                    {t("columns.actor")}
                  </th>
                  <th scope="col" className="px-3.5 py-2.5">
                    {t("columns.action")}
                  </th>
                  <th scope="col" className="px-3.5 py-2.5">
                    {t("columns.target")}
                  </th>
                  <th scope="col" className="px-3.5 py-2.5">
                    {t("columns.change")}
                  </th>
                  <th scope="col" className="px-3.5 py-2.5">
                    {t("columns.reason")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {state.page.items.map((entry) => (
                  <tr key={entry.id} className="transition-colors hover:bg-sunken/40">
                    <td className="px-3.5 py-2.5 align-top text-xs whitespace-nowrap text-ink-muted tabular-nums">
                      <div>{formatWhen(t, entry.at)}</div>
                      <div className="font-mono text-[11px] text-ink-muted">#{entry.id}</div>
                    </td>
                    <td className="px-3.5 py-2.5 align-top text-xs">
                      <div className="font-semibold text-ink">{entry.actor.name}</div>
                      <div className="font-mono text-[11px] text-ink-muted">
                        {entry.actor.subject}
                      </div>
                    </td>
                    <td className="px-3.5 py-2.5 align-top text-xs whitespace-nowrap">
                      <span className="inline-flex rounded-md border border-border bg-sunken px-2 py-0.5 font-mono text-[11px] font-semibold text-ink">
                        {entry.action}
                      </span>
                    </td>
                    <td className="px-3.5 py-2.5 align-top text-xs tabular-nums">
                      <div className="font-semibold text-ink">{entry.record_type}</div>
                      <div className="font-mono text-[11px] text-ink-muted">{entry.record_id}</div>
                    </td>
                    <td className="px-3.5 py-2.5 align-top text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="max-w-xs truncate font-mono text-[11px] text-ink-muted">
                          {summarizeChange(entry.old_value, entry.new_value, t("noValue"))}
                        </span>
                        <Button
                          type="button"
                          variant="quiet"
                          onClick={() => setSelected(entry)}
                          className="min-h-6 px-2 text-[11px]"
                        >
                          {t("viewDetail")}
                        </Button>
                      </div>
                    </td>
                    <td className="max-w-xs px-3.5 py-2.5 align-top text-xs text-ink">
                      {entry.reason ? (
                        <span>{entry.reason}</span>
                      ) : (
                        <span className="text-ink-muted">{t("noReason")}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <span className="text-xs text-ink-muted tabular-nums">
              {t("pagination.showing", { count: state.page.items.length })}
            </span>
            <div className="flex flex-wrap items-center gap-2">
              {state.activeBeforeId !== undefined && (
                <Link
                  href={buildAuditHref(filters)}
                  className="inline-flex min-h-7 items-center rounded border border-border bg-surface px-3 text-xs font-semibold text-ink-muted no-underline transition-colors hover:bg-sunken hover:text-ink"
                >
                  {t("pagination.backToNewest")}
                </Link>
              )}
              {state.page.has_more && state.page.next_before_id !== null && (
                <Link
                  href={buildAuditHref(filters, state.page.next_before_id)}
                  className="inline-flex min-h-7 items-center rounded border border-accent/35 bg-accent-soft px-3 text-xs font-semibold text-accent no-underline transition-colors hover:bg-accent hover:text-on-accent"
                >
                  {t("pagination.loadOlder")}
                </Link>
              )}
            </div>
          </div>
        </>
      )}

      <Drawer
        open={selected !== null}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
        title={selected ? t("detailTitle", { id: selected.id }) : ""}
        description={
          selected ? `${selected.action} · ${selected.record_type} (${selected.record_id})` : undefined
        }
        size="wide"
      >
        {selected && (
          <div className="space-y-4">
            <dl className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-canvas p-3.5 text-xs sm:grid-cols-2">
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.when")}</dt>
                <dd className="mt-0.5 text-ink tabular-nums">
                  <div>{formatWhen(t, selected.at)}</div>
                  <div className="font-mono text-[11px] text-ink-muted">{selected.at}</div>
                </dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.actor")}</dt>
                <dd className="mt-0.5 font-semibold text-ink">{selected.actor.name}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.subject")}</dt>
                <dd className="mt-0.5 font-mono text-ink">{selected.actor.subject}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.issuer")}</dt>
                <dd className="mt-0.5 font-mono break-all text-ink">{selected.actor.issuer}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.action")}</dt>
                <dd className="mt-0.5 font-mono text-ink">{selected.action}</dd>
              </div>
              <div>
                <dt className="font-semibold text-ink-muted">{t("detailFields.target")}</dt>
                <dd className="mt-0.5 font-mono text-ink tabular-nums">
                  {selected.record_type} · {selected.record_id}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="font-semibold text-ink-muted">{t("detailFields.reason")}</dt>
                <dd className="mt-0.5 text-ink">{selected.reason ?? t("noReason")}</dd>
              </div>
            </dl>

            <div className="space-y-1.5">
              <h3 className="m-0 text-xs font-semibold text-ink-muted">
                {t("detailFields.oldValue")}
              </h3>
              <pre className="m-0 overflow-x-auto rounded-md border border-border bg-sunken p-3 font-mono text-xs text-ink">
                {formatJsonBlock(selected.old_value)}
              </pre>
            </div>

            <div className="space-y-1.5">
              <h3 className="m-0 text-xs font-semibold text-ink-muted">
                {t("detailFields.newValue")}
              </h3>
              <pre className="m-0 overflow-x-auto rounded-md border border-border bg-sunken p-3 font-mono text-xs text-ink">
                {formatJsonBlock(selected.new_value)}
              </pre>
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
