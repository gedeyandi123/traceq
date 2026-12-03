import { useTranslations } from "next-intl";
import Link from "next/link";

import type { AuditTrailPage } from "@/api/client";
import { AuditDetailButton } from "@/components/AuditDetail";
import { AuditIntegrityBar } from "@/components/AuditIntegrityBar";
import { formatWhen } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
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

const KNOWN_AUDIT_ACTIONS = [
  "decision recorded",
  "run imported",
  "equipment registered",
  "equipment updated",
  "vault document uploaded",
  "review round opened",
  "review round closed",
  "pre-review report exported",
  "draft step mapped",
  "finding reason recorded",
  "step attributes set",
  "missed number disposition recorded",
  "test step written",
  "test step removed",
  "protocol started",
  "protocol submitted",
  "protocol approved",
  "protocol returned",
  "protocol withdrawn",
  "execution started",
  "execution completed",
  "attempt recorded",
  "attempt corrected",
  "attempt retested",
  "witness confirmed",
  "deviation opened",
  "deviation investigation recorded",
  "deviation submitted",
  "deviation closed",
  "deviation returned",
  "qualification report approved",
  "access review signed",
] as const;

const KNOWN_RECORD_TYPES = [
  "proposal",
  "run",
  "equipment",
  "vault_document",
  "review_round",
  "upload_job",
  "protocol",
  "protocol_step_attribute",
  "protocol_draft_mapping",
  "protocol_finding_reason",
  "missed_number",
  "written_test_step",
  "execution",
  "execution_attempt",
  "execution_attempt_version",
  "execution_deviation",
  "report_export",
  "access_review",
] as const;

const KNOWN_ACTION_SET = new Set<string>(KNOWN_AUDIT_ACTIONS);
const KNOWN_RECORD_TYPE_SET = new Set<string>(KNOWN_RECORD_TYPES);

type AuditT = ReturnType<typeof useTranslations<"audit">>;

function localizeAction(t: AuditT, action: string): string {
  if (KNOWN_ACTION_SET.has(action)) {
    return t(`actions.${action as (typeof KNOWN_AUDIT_ACTIONS)[number]}`);
  }
  return action;
}

function localizeRecordType(t: AuditT, recordType: string): string {
  if (KNOWN_RECORD_TYPE_SET.has(recordType)) {
    return t(`recordTypes.${recordType as (typeof KNOWN_RECORD_TYPES)[number]}`);
  }
  return recordType;
}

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

function formatScalar(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return `[${value.length}]`;
  return JSON.stringify(value);
}

function formatHumanObject(obj: Record<string, unknown>, maxLen = 56): string {
  const parts: string[] = [];
  for (const [key, val] of Object.entries(obj)) {
    if (val === null || val === undefined) continue;
    parts.push(`${key}: ${formatScalar(val)}`);
    if (parts.length >= 2) break;
  }
  const summary = parts.length > 0 ? parts.join(", ") : JSON.stringify(obj);
  return summary.length <= maxLen ? summary : `${summary.slice(0, maxLen - 1)}…`;
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function summarizeChange(oldValue: unknown, newValue: unknown, fallback: string): string {
  const hasOld = oldValue !== null && oldValue !== undefined;
  const hasNew = newValue !== null && newValue !== undefined;
  if (!hasOld && !hasNew) return fallback;

  if (isPlainObject(oldValue) && isPlainObject(newValue)) {
    const diffs: string[] = [];
    const keys = new Set([...Object.keys(oldValue), ...Object.keys(newValue)]);
    for (const k of keys) {
      const ov = oldValue[k];
      const nv = newValue[k];
      if (JSON.stringify(ov) !== JSON.stringify(nv)) {
        diffs.push(`${k}: ${formatScalar(ov)} → ${formatScalar(nv)}`);
        if (diffs.length >= 2) break;
      }
    }
    if (diffs.length > 0) {
      const joined = diffs.join("; ");
      return joined.length <= 64 ? joined : `${joined.slice(0, 63)}…`;
    }
  }

  if (!hasOld) {
    return isPlainObject(newValue)
      ? formatHumanObject(newValue)
      : `→ ${formatScalar(newValue)}`;
  }
  if (!hasNew) {
    return isPlainObject(oldValue)
      ? `${formatHumanObject(oldValue)} → —`
      : `${formatScalar(oldValue)} → —`;
  }
  const left = isPlainObject(oldValue) ? formatHumanObject(oldValue, 28) : formatScalar(oldValue);
  const right = isPlainObject(newValue) ? formatHumanObject(newValue, 28) : formatScalar(newValue);
  return `${left} → ${right}`;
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
    <div className="space-y-4">
      <Alert tone="info" title={t("adrNoticeTitle")}>
        <p className="m-0 text-ink">{t("adrNotice")}</p>
      </Alert>

      {state.kind === "ok" && <AuditIntegrityBar chainHead={state.page.chain_head} />}

      <form
        key={filterKey}
        method="get"
        action="/audit"
        aria-label={t("filters.ariaLabel")}
        className="rounded-lg border border-border bg-surface p-3.5 shadow-xs"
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

        <div className="mt-3 hidden peer-checked:block sm:mt-0 sm:block">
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
              <FieldSelect
                name="action"
                defaultValue={filters.action ?? ""}
                className="w-full text-xs"
              >
                <option value="">{t("filters.actionAll")}</option>
                {customAction && <option value={customAction}>{customAction}</option>}
                {KNOWN_AUDIT_ACTIONS.map((act) => (
                  <option key={act} value={act}>
                    {localizeAction(t, act)}
                  </option>
                ))}
              </FieldSelect>
            </label>
            <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
              <span>{t("filters.recordType")}</span>
              <FieldSelect
                name="record_type"
                defaultValue={filters.record_type ?? ""}
                className="w-full text-xs"
              >
                <option value="">{t("filters.recordTypeAll")}</option>
                {customRecordType && <option value={customRecordType}>{customRecordType}</option>}
                {KNOWN_RECORD_TYPES.map((rt) => (
                  <option key={rt} value={rt}>
                    {localizeRecordType(t, rt)}
                  </option>
                ))}
              </FieldSelect>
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
            <Button type="submit" variant="primary" size="sm">
              {t("filters.apply")}
            </Button>
            <Link href="/audit" className={buttonClasses("secondary", "sm", "no-underline")}>
              {t("filters.reset")}
            </Link>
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
                      {localizeAction(t, entry.action)}
                    </span>
                  </td>
                  <td className="tabular-nums">
                    <div title={entry.record_type} className="font-semibold text-ink">
                      {localizeRecordType(t, entry.record_type)}
                    </div>
                    <div className="font-mono text-[11px] text-ink-muted">{entry.record_id}</div>
                  </td>
                  <td>
                    <span className="block max-w-xs truncate text-[11px] text-ink-muted">
                      {summarizeChange(entry.old_value, entry.new_value, t("noValue"))}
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
