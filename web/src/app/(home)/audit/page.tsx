import type { Metadata } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations } from "next-intl/server";

import { isOidcMode } from "@/auth/oidc";
import { AuditView, type AuditFilters } from "@/components/AuditView";
import { dayBoundary } from "@/components/formatWhen";
import { pickClientMessages, ROOT_CLIENT_NAMESPACES } from "@/i18n/clientMessages";
import { LOCALE } from "@/i18n/request";
import { fetchAuditTrailServer } from "@/runs/fetchers";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const [audit, app] = await Promise.all([getTranslations("audit"), getTranslations("app")]);
  return { title: { absolute: `${audit("title")} · ${app("title")}` } };
}

function firstParam(raw: string | string[] | undefined): string | undefined {
  const value = Array.isArray(raw) ? raw[0] : raw;
  const trimmed = value?.trim();
  return trimmed ? trimmed : undefined;
}

function parsePositiveInt(raw: string | undefined): number | undefined {
  if (!raw || !/^\d+$/.test(raw)) return undefined;
  const parsed = Number(raw);
  return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : undefined;
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

function toApiFromAt(raw: string | undefined): string | undefined {
  if (!raw) return undefined;
  return DATE_ONLY.test(raw) ? dayBoundary(raw, "start") : raw;
}

function toApiToAt(raw: string | undefined): string | undefined {
  if (!raw) return undefined;
  return DATE_ONLY.test(raw) ? dayBoundary(raw, "end") : raw;
}

/** Read-only Audit Trail (`/audit`, Issue #458). */
export default async function AuditPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [t, allMessages] = await Promise.all([getTranslations("audit"), getMessages()]);
  const clientMessages = pickClientMessages(allMessages, [...ROOT_CLIENT_NAMESPACES, "audit"]);
  const raw = await searchParams;

  const actor = firstParam(raw.actor);
  const action = firstParam(raw.action);
  const recordType = firstParam(raw.record_type);
  const recordId = firstParam(raw.record_id);
  const fromRaw = firstParam(raw.from_at);
  const toRaw = firstParam(raw.to_at);
  const beforeId = parsePositiveInt(firstParam(raw.before_id));

  const filters: AuditFilters = {
    ...(actor ? { actor } : {}),
    ...(action ? { action } : {}),
    ...(recordType ? { record_type: recordType } : {}),
    ...(recordId ? { record_id: recordId } : {}),
    ...(fromRaw ? { from_at: DATE_ONLY.test(fromRaw) ? fromRaw : fromRaw.slice(0, 10) } : {}),
    ...(toRaw ? { to_at: DATE_ONLY.test(toRaw) ? toRaw : toRaw.slice(0, 10) } : {}),
  };

  const res = await fetchAuditTrailServer({
    before_id: beforeId,
    actor,
    action,
    record_type: recordType,
    record_id: recordId,
    from_at: toApiFromAt(fromRaw),
    to_at: toApiToAt(toRaw),
  });

  const viewState =
    res.kind === "ok"
      ? ({ kind: "ok", page: res.data, filters, activeBeforeId: beforeId } as const)
      : res.kind === "invalid"
        ? ({ kind: "invalid", filters } as const)
        : res;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="m-0 text-xl font-bold tracking-tight text-ink">{t("title")}</h1>
        <p className="mt-1 mb-0 max-w-3xl text-sm text-ink-muted">{t("lead")}</p>
      </div>

      <NextIntlClientProvider locale={LOCALE} messages={clientMessages}>
        <AuditView state={viewState} oidcMode={isOidcMode()} />
      </NextIntlClientProvider>
    </div>
  );
}
