"use client";

import { AlertCircle, ChevronDown, Info } from "lucide-react";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ProtocolView } from "@/api/client";
import type { SigningAuthState } from "@/auth/session";
import type { ProtocolFormActionState } from "@/protocol/actions";
import type { DecisionView } from "./Decisions";
import { DecisionNoticeBanner } from "./FindingDecisionPanel";
import { DraftSourcePanel, DraftStepsPanel } from "./DraftProtocolPanels";
import { EarlierCopies, FrozenCopy } from "./FrozenCopy";
import { MissedNumbers } from "./MissedNumbers";
import { ProtocolChecklistPanel } from "./ProtocolChecklistPanel";
import { ProtocolRowDrawer } from "./ProtocolRowDrawer";
import { ProtocolRowsTable } from "./ProtocolRowsTable";
import { ProtocolHistory, ProtocolStatusPanel, StartForm } from "./ProtocolStatusPanel";
import { useRunShell } from "./RunShellContext";
import { FilterBar } from "./ui/FilterBar";
import { useTriageKeyboardNav } from "@/lib/keyboard";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/Tabs";
import { EmptyState } from "./ui/ui";

type RowFilter = "all" | "blocking" | "vendor" | "testStep";

/** Why the API refused a start or a withdrawal, as the page reports it. */
export type ProtocolError =
  | "conflict"
  | "conflict_open_protocol"
  | "conflict_not_draft"
  | "conflict_blocked"
  | "conflict_stale_copy"
  | "conflict_sod"
  | "conflict_existing_step"
  | "refused"
  | "invalid"
  | "forbidden"
  | "unauthorized"
  | "reauth_required"
  | "stale_draft"
  | "stale_reference_run"
  | "pinned_behind"
  | "uploader_approves"
  | "failed";

type Action = (formData: FormData) => void | Promise<void>;
type InlineAction = (
  prevState: ProtocolFormActionState,
  formData: FormData,
) => Promise<ProtocolFormActionState>;

/** The forms' server actions (start, withdraw, write or remove a written Test Step, edit a
 * drafted one, answer a missed requirement number, submit), for a viewer with the deciding role;
 * `null` for any other viewer, who sees no controls. */
export type ProtocolControls = {
  start: Action;
  withdraw: Action;
  withdrawInline?: InlineAction;
  write: Action;
  remove: Action;
  edit: Action;
  answer: Action;
  submit: Action;
  writeInline?: InlineAction;
  removeInline?: InlineAction;
  editInline?: InlineAction;
  answerInline?: InlineAction;
  updateAttributesInline?: InlineAction;
  mapInline?: InlineAction;
  giveReasonInline?: InlineAction;
} | null;

/** The approve and return actions, for a viewer with the approving role; `null` otherwise. */
export type ApprovalControls = {
  approve: Action;
  return: Action;
  returnInline?: InlineAction;
} | null;

type T = ReturnType<typeof useTranslations<"protocol">>;

const LIMITS = ["oneStep", "combined", "noPrint", "notSignature"] as const;

/** The known limits of the Protocol assembled in TraceQ (ADR 0012), collapsed by default. */
function Limits({ t }: { t: T }) {
  const [open, setOpen] = useState(false);
  return (
    <aside
      aria-labelledby="protocol-limits"
      className="rounded-lg border border-border bg-surface px-4 py-2.5 text-xs"
    >
      <h2 id="protocol-limits" className="m-0 text-xs font-semibold">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className="flex w-full cursor-pointer items-center justify-between gap-2 text-left text-xs font-semibold text-ink-muted hover:text-ink"
        >
          <span>{t("limitsTitle")}</span>
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 transition-transform ${open ? "rotate-180" : ""}`}
            aria-hidden="true"
          />
        </button>
      </h2>
      <ul hidden={!open} className="mt-2 mb-0 list-disc space-y-1 pl-5 text-ink-muted">
        {LIMITS.map((k) => (
          <li key={k}>{t(`limits.${k}`)}</li>
        ))}
      </ul>
    </aside>
  );
}

/** The Protocol assembled in TraceQ from a run (spec #247, ADR 0012, ADR 0014):
 * Sticky Submission Readiness Bar, Radix Tabs (Baris Protokol, Nomor Terlewat & URS,
 * Riwayat & Salinan), Opsi A compact table + 640px Slide-Over Drawer, Confirmation Modals
 * for destructive actions, FrozenCopy + ApprovalForms (Dewi), and ADR 0012 Limits. */
export function AssembledProtocolView({
  protocol,
  runId,
  decisions,
  controls,
  approval = null,
  signingAuth = { oidcMode: false, reauthAuthTime: null, signer: null },
  initialReauthTarget = null,
  error,
  initialSelected = null,
  hasDraft = false,
}: {
  protocol: ProtocolView | null;
  runId: string;
  decisions: DecisionView;
  controls: ProtocolControls;
  approval?: ApprovalControls;
  signingAuth?: SigningAuthState;
  initialReauthTarget?: string | null;
  error?: ProtocolError;
  initialSelected?: string | null;
  /** The run read a Protocol Draft, so the Protocol can be started from it. */
  hasDraft?: boolean;
}) {
  const t = useTranslations("protocol");
  const { setDrawerOpen } = useRunShell();

  const rows = protocol?.rows ?? null;
  const blocking = rows?.filter((r) => r.blockers.length > 0).length ?? 0;
  const unansweredMissed = (protocol?.urs ?? [])
    .flatMap((u) => u.missed)
    .filter((m) => m.blocking).length;

  const unresolvedSteps = (protocol?.draft_steps ?? []).filter((e) => !e.resolved).length;

  const [activeTab, setActiveTab] = useState<string>(rows !== null ? "rows" : "copy");
  const [rowFilter, setRowFilter] = useState<RowFilter>("all");
  const [selectedReq, setSelectedReq] = useState<string | null>(initialSelected);
  const lastSelectedReqRef = useRef<string | null>(initialSelected);
  useEffect(() => {
    if (selectedReq !== null) lastSelectedReqRef.current = selectedReq;
  }, [selectedReq]);
  const [isFormDirty, setIsFormDirty] = useState(false);
  const [pendingReq, setPendingReq] = useState<string | null | undefined>(undefined);
  const [pendingRowFilter, setPendingRowFilter] = useState<RowFilter | undefined>(undefined);

  // A refused action (notably a stale-draft conflict) must be seen: move focus to the alert, after
  // any signature dialog has closed and Radix has handed focus back to its trigger.
  const alertRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!error) return;
    const id = window.setTimeout(() => alertRef.current?.focus(), 50);
    return () => window.clearTimeout(id);
  }, [error]);

  useEffect(() => {
    setDrawerOpen(selectedReq !== null);
    return () => setDrawerOpen(false);
  }, [selectedReq, setDrawerOpen]);

  useEffect(() => {
    if (!selectedReq || typeof document === "undefined") return;
    const el = document.getElementById(`row-${selectedReq}`);
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest" });
    }
  }, [selectedReq]);

  const matchesRowFilter = useCallback(
    (r: NonNullable<typeof rows>[number], f: RowFilter) => {
      if (f === "blocking") return r.blockers.length > 0;
      if (f === "vendor") return r.kind === "vendor_reference";
      if (f === "testStep") return r.kind === "test_step";
      return true;
    },
    [],
  );

  const filteredRows = useMemo(() => {
    if (!rows) return [];
    return rows.filter((r) => matchesRowFilter(r, rowFilter));
  }, [rows, rowFilter, matchesRowFilter]);

  const selectedIndex = useMemo(
    () => (selectedReq ? filteredRows.findIndex((r) => r.requirement === selectedReq) : -1),
    [filteredRows, selectedReq],
  );
  const selectedRow =
    rows && selectedReq
      ? (filteredRows[selectedIndex] ?? rows.find((r) => r.requirement === selectedReq) ?? null)
      : null;

  const syncSelectedUrl = useCallback(
    (nextReq: string | null) => {
      if (typeof window === "undefined") return;
      const base = `/runs/${encodeURIComponent(runId)}/protocol`;
      const qs = new URLSearchParams(window.location.search);
      if (nextReq) qs.set("selected", nextReq);
      else qs.delete("selected");
      const q = qs.toString();
      window.history.replaceState(null, "", q ? `${base}?${q}` : base);
    },
    [runId],
  );

  const applySelection = useCallback(
    (nextReq: string | null) => {
      setSelectedReq(nextReq);
      setIsFormDirty(false);
      setPendingReq(undefined);
      syncSelectedUrl(nextReq);
    },
    [syncSelectedUrl],
  );

  const requestSelection = useCallback(
    (nextReq: string | null) => {
      if (nextReq === selectedReq) return;
      if (selectedReq !== null && isFormDirty) {
        setPendingReq(nextReq);
        return;
      }
      applySelection(nextReq);
    },
    [selectedReq, isFormDirty, applySelection],
  );

  const requestRowFilter = useCallback(
    (nextFilter: RowFilter) => {
      if (nextFilter === rowFilter) return;
      if (selectedReq !== null && rows) {
        const current = rows.find((r) => r.requirement === selectedReq);
        const staysVisible = current !== undefined && matchesRowFilter(current, nextFilter);
        if (!staysVisible && isFormDirty) {
          setPendingRowFilter(nextFilter);
          return;
        }
        if (!staysVisible) {
          setRowFilter(nextFilter);
          applySelection(null);
          return;
        }
      }
      setRowFilter(nextFilter);
    },
    [rowFilter, selectedReq, rows, matchesRowFilter, isFormDirty, applySelection],
  );

  const filteredReqs = useMemo(() => filteredRows.map((r) => r.requirement), [filteredRows]);

  const rowSummary = useMemo(() => {
    if (!rows) return { total: 0, blocking: 0, vendor: 0, testStep: 0 };
    let vendor = 0;
    let testStep = 0;
    for (const r of rows) {
      if (r.kind === "vendor_reference") vendor += 1;
      else if (r.kind === "test_step") testStep += 1;
    }
    return { total: rows.length, blocking, vendor, testStep };
  }, [rows, blocking]);

  const rowFilterOptions = useMemo(
    () => [
      { id: "all" as const, label: t("filters.all"), count: rowSummary.total },
      { id: "blocking" as const, label: t("filters.blocking"), count: rowSummary.blocking },
      { id: "vendor" as const, label: t("filters.vendor"), count: rowSummary.vendor },
      { id: "testStep" as const, label: t("filters.testStep"), count: rowSummary.testStep },
    ],
    [rowSummary, t],
  );

  const normalizedDraftTab =
    activeTab === "missed" ||
    activeTab === "history" ||
    (activeTab === "draftSteps" && protocol?.draft_steps)
      ? activeTab
      : "rows";

  useTriageKeyboardNav({
    items: filteredReqs,
    selectedId: selectedReq,
    onSelect: requestSelection,
    enabled: rows !== null && normalizedDraftTab === "rows",
  });

  const navigateToRow = useCallback(
    (req: string) => {
      setActiveTab("rows");
      setRowFilter("all");
      requestSelection(req);
      if (typeof window !== "undefined") {
        const reduced =
          typeof window.matchMedia === "function" &&
          window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        window.requestAnimationFrame(() => {
          const el = document.getElementById(`row-${req}`);
          if (el && typeof el.scrollIntoView === "function") {
            el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
          }
        });
      }
    },
    [requestSelection],
  );

  const navigateToMissed = useCallback(() => {
    setActiveTab("missed");
    if (typeof window !== "undefined") {
      const reduced =
        typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.requestAnimationFrame(() => {
        const el = document.getElementById("protocol-missed");
        if (el && typeof el.scrollIntoView === "function") {
          el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
        }
      });
    }
  }, []);

  return (
    <div className="space-y-1.5">
      {error && (
        <div
          ref={alertRef}
          tabIndex={-1}
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-fail-edge bg-fail-soft px-3.5 py-2.5 text-xs text-fail"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{t(`errors.${error}`)}</span>
        </div>
      )}

      <DecisionNoticeBanner view={decisions} approver={approval !== null} />

      {protocol === null ? (
        <EmptyState title={t("none")}>
          <p className="m-0 mb-3 text-xs text-ink-muted">{t("noneBody")}</p>
          <StartForm
            t={t}
            runId={runId}
            action={controls}
            again={false}
            hasDraft={hasDraft}
            centered
            headingLevel="h2"
          />
        </EmptyState>
      ) : (
        <>
          <ProtocolStatusPanel
            t={t}
            protocol={protocol}
            runId={runId}
            controls={controls}
            approval={approval}
            signingAuth={signingAuth}
            initialReauthTarget={initialReauthTarget}
            error={error}
            hasDraft={hasDraft}
          />

          <DraftSourcePanel t={t} protocol={protocol} />

          {rows !== null && (
            <>
              {protocol.checklist && (
                <ProtocolChecklistPanel
                  t={t}
                  items={protocol.checklist}
                  runId={runId}
                  protocolId={protocol.id}
                  draftHash={protocol.draft_hash}
                  latestDraftRev={protocol.source ? (protocol.latest_draft_rev ?? null) : null}
                  controls={controls}
                  signingAuth={signingAuth}
                  initialReauthTarget={initialReauthTarget}
                  error={error}
                  onNavigateToRow={navigateToRow}
                  onNavigateToMissed={navigateToMissed}
                />
              )}

              <Tabs value={normalizedDraftTab} onValueChange={setActiveTab}>
                <TabsList>
                  <TabsTrigger value="rows">
                    <span>{t("tabs.rows")}</span>
                    <span className="rounded-full bg-sunken px-1.5 py-0.5 text-[11px] text-ink-muted tabular-nums">
                      {rows.length}
                    </span>
                  </TabsTrigger>
                  {protocol.draft_steps && (
                    <TabsTrigger value="draftSteps">
                      <span>{t("draftFlow.steps.tab")}</span>
                      {unresolvedSteps > 0 && (
                        <span className="rounded-full border border-fail-edge bg-fail-soft px-1.5 py-0.5 text-[11px] font-semibold text-fail tabular-nums">
                          {unresolvedSteps}
                        </span>
                      )}
                    </TabsTrigger>
                  )}
                  <TabsTrigger value="missed">
                    <span>{t("tabs.missed")}</span>
                    {unansweredMissed > 0 && (
                      <span className="rounded-full border border-fail-edge bg-fail-soft px-1.5 py-0.5 text-[11px] font-semibold text-fail tabular-nums">
                        {unansweredMissed}
                      </span>
                    )}
                  </TabsTrigger>
                  <TabsTrigger value="history">{t("tabs.history")}</TabsTrigger>
                </TabsList>

                <TabsContent value="rows" className="space-y-3">
                  <FilterBar
                    ariaLabel={t("rows")}
                    options={rowFilterOptions}
                    activeId={rowFilter}
                    onSelect={requestRowFilter}
                  />
                  <section aria-labelledby="protocol-rows" className="space-y-2">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h2 id="protocol-rows" className="m-0 text-sm font-bold text-ink">
                        {t("rows")}
                      </h2>
                      <span className="text-xs font-medium text-ink-muted tabular-nums">
                        {t("summary", {
                          rows: rowSummary.total,
                          blocking: rowSummary.blocking,
                          vendor: rowSummary.vendor,
                          testStep: rowSummary.testStep,
                        })}
                      </span>
                    </div>
                    <ProtocolRowsTable
                      rows={filteredRows}
                      runId={runId}
                      selectedRequirement={selectedReq}
                      onSelect={requestSelection}
                    />
                  </section>
                </TabsContent>

                {protocol.draft_steps && (
                  <TabsContent value="draftSteps">
                    <DraftStepsPanel t={t} protocol={protocol} decisions={decisions} controls={controls} />
                  </TabsContent>
                )}

                <TabsContent value="missed">
                  <MissedNumbers
                    t={t}
                    urs={protocol.urs ?? null}
                    runId={runId}
                    protocolId={protocol.id}
                    answer={controls?.answer ?? null}
                    answerInline={controls?.answerInline}
                  />
                </TabsContent>

                <TabsContent value="history" className="space-y-4">
                  <ProtocolHistory t={t} events={protocol.events} headingLevel="h2" />
                  {protocol.submissions.length > 0 && (
                    <EarlierCopies t={t} earlier={protocol.submissions} headingLevel="h2" />
                  )}
                </TabsContent>
              </Tabs>

              <ProtocolRowDrawer
                row={selectedRow}
                runId={runId}
                protocolId={protocol.id}
                decisions={decisions}
                controls={controls}
                open={selectedRow !== null}
                rowIndex={selectedIndex}
                totalRows={filteredRows.length}
                dirtyPrompt={pendingReq !== undefined || pendingRowFilter !== undefined}
                onClose={() => requestSelection(null)}
                onCloseAutoFocus={(event) => {
                  const targetReq = lastSelectedReqRef.current;
                  if (!targetReq) return;
                  const btn = document.getElementById(`row-${targetReq}`)?.querySelector("button");
                  if (btn instanceof HTMLElement) {
                    event.preventDefault();
                    btn.focus();
                  }
                }}
                onPrev={() => {
                  if (selectedIndex > 0) {
                    const prev = filteredRows[selectedIndex - 1];
                    if (prev) requestSelection(prev.requirement);
                  }
                }}
                onNext={() => {
                  if (selectedIndex >= 0 && selectedIndex < filteredRows.length - 1) {
                    const next = filteredRows[selectedIndex + 1];
                    if (next) requestSelection(next.requirement);
                  }
                }}
                onDirtyChange={setIsFormDirty}
                onDiscardAndProceed={() => {
                  if (pendingReq !== undefined) {
                    applySelection(pendingReq);
                  } else if (pendingRowFilter !== undefined) {
                    setRowFilter(pendingRowFilter);
                    setPendingRowFilter(undefined);
                    applySelection(null);
                  }
                }}
                onCancelProceed={() => {
                  setPendingReq(undefined);
                  setPendingRowFilter(undefined);
                }}
              />
            </>
          )}

          {rows === null && protocol.status !== "withdrawn" && (
            <>
              <div className="flex items-center gap-2 rounded-md border border-border bg-canvas px-3 py-1 text-[11px] text-ink-muted">
                <Info className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{t("notDraftRows")}</span>
              </div>

              <Tabs value={activeTab === "history" ? "history" : "copy"} onValueChange={setActiveTab}>
                <TabsList>
                  <TabsTrigger value="copy">{t("tabs.frozenCopy")}</TabsTrigger>
                  <TabsTrigger value="history">{t("tabs.history")}</TabsTrigger>
                </TabsList>

                <TabsContent value="copy" className="pt-1.5">
                  {protocol.submission && (
                    <FrozenCopy
                      t={t}
                      submission={protocol.submission}
                      earlier={protocol.submissions.filter(
                        (x) => x.event_id !== protocol.submission?.event_id,
                      )}
                      runId={runId}
                    />
                  )}
                </TabsContent>

                <TabsContent value="history" className="space-y-4">
                  <ProtocolHistory t={t} events={protocol.events} headingLevel="h2" />
                  {protocol.submissions.length > 0 && (
                    <EarlierCopies t={t} earlier={protocol.submissions} headingLevel="h2" />
                  )}
                </TabsContent>
              </Tabs>
            </>
          )}

          {protocol.status === "withdrawn" && (
            <div className="space-y-4">
              <ProtocolHistory t={t} events={protocol.events} headingLevel="h2" />
              {protocol.submissions.length > 0 && (
                <EarlierCopies t={t} earlier={protocol.submissions} headingLevel="h2" />
              )}
            </div>
          )}
        </>
      )}

      <Limits t={t} />
    </div>
  );
}
