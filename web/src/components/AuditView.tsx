import { useTranslations } from "next-intl";
import Link from "next/link";

import type { AuditTrailPage } from "@/api/client";
import { AuditDetailButton } from "@/components/AuditDetail";
import { AuditIntegrityBar } from "@/components/AuditIntegrityBar";
import {
  KNOWN_AUDIT_ACTIONS,
  KNOWN_RECORD_TYPES,
  localizeAuditAction,
  localizeAuditRecordType,
  summarizeAuditChange,
} from "@/components/auditLabels";
import { formatWhen } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
import { Disclosure } from "@/components/ui/Disclosure";
import { FieldInput, FieldSelect } from "@/components/ui/FormControls";
import { SignedOutAlert } from "@/components/ui/SignedOutAlert";
import { Button, buttonClasses, DataTable, EmptyState } from "@/components/ui/ui";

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
  | {
      kind: "ok";
      page: AuditTrailPage;
      filters: AuditFilters;
      activeBeforeId?: number;
    };

const KNOWN_ACTION_SET = new Set<string>(KNOWN_AUDIT_ACTIONS);
const KNOWN_RECORD_TYPE_SET = new Set<string>(KNOWN_RECORD_TYPES);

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

/** Read-only Audit Trail screen: a server component; only the detail drawer is a client island (`/audit`, Issue #458). */
export function AuditView({
  state,
  oidcMode = false,
}: {
  state: AuditViewState;
  oidcMode?: boolean;
}) {
  const t = useTranslations("audit");
  const signin = useTranslations("signin");

  if (state.kind === "unauthorized") {
    return (
      <SignedOutAlert
        message={oidcMode ? t("signedOutBannerOidc") : t("signedOutBanner")}
        signInHref="/signin?next=/audit"
        signInLabel={oidcMode ? signin("linkOidc") : signin("link")}
      />
    );
  }

  if (state.kind === "unavailable") {
    return <EmptyState title={t("unavailableTitle")}>{t("unavailable")}</EmptyState>;
  }

  const { filters } = state;
  const filterKey = JSON.stringify(filters);
  const activeFilterCount = Object.values(filters).filter(Boolean).length;
  const hasActiveFilters = activeFilterCount > 0;
  const customAction =
    filters.action && !KNOWN_ACTION_SET.has(filters.action) ? filters.action : null;
  const customRecordType =
    filters.record_type && !KNOWN_RECORD_TYPE_SET.has(filters.record_type)
      ? filters.record_type
      : null;

  return (
    <div className="space-y-1.5">
      <Disclosure
        title={t("adrNoticeTitle")}
        tone="sunken"
        defaultOpen={false}
        className="[&>summary]:py-1"
      >
        <p className="m-0 text-xs text-ink">{t("adrNotice")}</p>
      </Disclosure>

      {state.kind === "ok" && <AuditIntegrityBar chainHead={state.page.chain_head} />}

      <form
        key={filterKey}
        method="get"
        action="/audit"
        aria-label={t("filters.ariaLabel")}
        className="rounded-lg border border-border bg-surface p-2 shadow-xs"
      >
        <input
          type="checkbox"
          id="audit-filters-toggle"
          defaultChecked={hasActiveFilters}
          className="peer sr-only sm:hidden"
        />
        <label
          htmlFor="audit-filters-toggle"
          className="flex cursor-pointer items-center justify-between gap-2 text-xs font-semibold text-ink select-none peer-focus-visible:rounded peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-focus sm:hidden"
        >
          <span>{t("filters.toggle")}</span>
          {hasActiveFilters && (
            <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent tabular-nums">
              {t("filters.activeCount", { count: activeFilterCount })}
            </span>
          )}
        </label>

        <div className="mt-2 hidden peer-checked:block sm:mt-0 sm:block">
          <div className="grid grid-cols-1 items-end gap-2 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-[minmax(170px,1.3fr)_minmax(140px,1fr)_minmax(140px,1fr)_minmax(120px,0.9fr)_minmax(120px,0.9fr)_minmax(120px,0.9fr)_auto]">
            <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-medium text-ink-muted">
              <span>{t("filters.actor")}</span>
              <FieldInput
                type="text"
                name="actor"
                defaultValue={filters.actor ?? ""}
                placeholder={t("filters.actorPlaceholder")}
                className="h-7 w-full py-0 text-xs"
              />
            </label>
            <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-medium text-ink-muted">
              <span>{t("filters.action")}</span>
              <FieldSelect
                name="action"
                defaultValue={filters.action ?? ""}
                className="h-7 w-full py-0 text-xs"
              >
                <option value="">{t("filters.actionAll")}</option>
                {customAction && <option value={customAction}>{customAction}</option>}
                {KNOWN_AUDIT_ACTIONS.map((act) => (
                  <option key={act} value={act}>
                    {localizeAuditAction(t, act)}
                  </option>
                ))}
              </FieldSelect>
            </label>
            <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-medium text-ink-muted">
              <span>{t("filters.recordType")}</span>
              <FieldSelect
                name="record_type"
                defaultValue={filters.record_type ?? ""}
                className="h-7 w-full py-0 text-xs"
              >
                <option value="">{t("filters.recordTypeAll")}</option>
                {customRecordType && <option value={customRecordType}>{customRecordType}</option>}
                {KNOWN_RECORD_TYPES.map((rt) => (
                  <option key={rt} value={rt}>
                    {localizeAuditRecordType(t, rt)}
                  </option>
                ))}
              </FieldSelect>
            </label>
            <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-medium text-ink-muted">
              <span>{t("filters.recordId")}</span>
              <FieldInput
                type="text"
                name="record_id"
                defaultValue={filters.record_id ?? ""}
                placeholder={t("filters.recordIdPlaceholder")}
                className="h-7 w-full py-0 text-xs"
              />
            </label>
            <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-medium text-ink-muted">
              <span>{t("filters.fromAt")}</span>
              <FieldInput
                type="date"
                name="from_at"
                defaultValue={filters.from_at ?? ""}
                className="h-7 w-full py-0 text-xs"
              />
            </label>
            <label className="flex min-w-0 flex-col gap-0.5 text-[11px] font-medium text-ink-muted">
              <span>{t("filters.toAt")}</span>
              <FieldInput
                type="date"
                name="to_at"
                defaultValue={filters.to_at ?? ""}
                className="h-7 w-full py-0 text-xs"
              />
            </label>
            <div className="flex flex-wrap items-center gap-1.5">
              <Button type="submit" variant="primary" size="sm">
                {t("filters.apply")}
              </Button>
              <Link href="/audit" className={buttonClasses("secondary", "sm", "no-underline")}>
                {t("filters.reset")}
              </Link>
            </div>
          </div>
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
          <DataTable density="dense">
            <thead>
              <tr>
                <th scope="col">{t("columns.when")}</th>
                <th scope="col">{t("columns.actor")}</th>
                <th scope="col">{t("columns.action")}</th>
                <th scope="col">{t("columns.target")}</th>
                <th scope="col">{t("columns.change")}</th>
                <th scope="col">{t("columns.reason")}</th>
                <th scope="col" className="text-right">
                  <span className="sr-only">{t("columns.detail")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {state.page.items.map((entry) => (
                <tr key={entry.id}>
                  <td className="whitespace-nowrap text-ink-muted tabular-nums">
                    <div>{formatWhen(t, entry.at)}</div>
                    <div className="font-mono text-[11px] text-ink-muted">#{entry.id}</div>
                  </td>
                  <td>
                    <div className="font-semibold text-ink">{entry.actor.name}</div>
                    <div className="font-mono text-[11px] text-ink-muted">
                      {entry.actor.subject}
                    </div>
                  </td>
                  <td className="whitespace-nowrap">
                    <span
                      title={entry.action}
                      className="inline-flex rounded-md border border-border bg-sunken px-2 py-0.5 text-[11px] font-semibold text-ink"
                    >
                      {localizeAuditAction(t, entry.action)}
                    </span>
                  </td>
                  <td className="tabular-nums">
                    <div title={entry.record_type} className="font-semibold text-ink">
                      {localizeAuditRecordType(t, entry.record_type)}
                    </div>
                    <div className="font-mono text-[11px] text-ink-muted">{entry.record_id}</div>
                  </td>
                  <td>
                    <span className="block max-w-xs truncate text-[11px] text-ink-muted">
                      {summarizeAuditChange(t, entry.old_value, entry.new_value, t("noValue"))}
                    </span>
                  </td>
                  <td className="max-w-xs text-ink">
                    {entry.reason ? (
                      <span>{entry.reason}</span>
                    ) : (
                      <span className="text-ink-muted">{t("noReason")}</span>
                    )}
                  </td>
                  <td className="text-right whitespace-nowrap">
                    <AuditDetailButton entry={entry} />
                  </td>
                </tr>
              ))}
            </tbody>
          </DataTable>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <span className="text-xs text-ink-muted tabular-nums">
              {t("pagination.showing", { count: state.page.items.length })}
            </span>
            <div className="flex flex-wrap items-center gap-2">
              {state.activeBeforeId !== undefined && (
                <Link
                  href={buildAuditHref(filters)}
                  className={buttonClasses("secondary", "sm", "no-underline")}
                >
                  {t("pagination.backToNewest")}
                </Link>
              )}
              {state.page.has_more && state.page.next_before_id !== null && (
                <Link
                  href={buildAuditHref(filters, state.page.next_before_id)}
                  className={buttonClasses("soft", "sm", "no-underline")}
                >
                  {t("pagination.loadOlder")}
                </Link>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
