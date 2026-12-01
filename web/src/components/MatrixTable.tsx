"use client";

import { ChevronDown, FileWarning, MapPin, RotateCcw, Truck } from "lucide-react";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { CoverageClass, Matrix, Proposal } from "@/api/client";
import type { DecisionView } from "@/components/Decisions";
import { DecisionCountsSummary, DecisionNoticeBanner } from "@/components/FindingDecisionPanel";
import { MatrixDrawer } from "@/components/MatrixDrawer";
import { formatValue, RequiredObservedUnit } from "@/components/RequiredObservedUnit";
import { useRunShell } from "@/components/RunShellContext";
import { FIELD_BASE_CLASS } from "@/components/ui/FormControls";
import { useTriageKeyboardNav } from "@/lib/keyboard";

export { formatValue };
import {
  CoverageStatusBadge,
  DecisionStateBadge,
  type CoverageBadgeKey,
} from "@/components/ui/StatusBadge";

const RISK: readonly CoverageBadgeKey[] = [
  "conflict",
  "gap",
  "partial",
  "site_only",
  "covered_by_vendor",
  "none",
];

const STATES: readonly Proposal["state"][] = ["undecided", "changed", "decided"];

export type MatrixFilter = {
  coverage?: CoverageBadgeKey;
  status?: Proposal["state"];
};

function buildMatrixUrl(
  base: string,
  coverage: CoverageBadgeKey | undefined,
  status: Proposal["state"] | undefined,
  selected: string | null,
): string {
  const qs = new URLSearchParams();
  if (coverage) qs.set("coverage", coverage);
  if (status) qs.set("status", status);
  if (selected) qs.set("selected", selected);
  const query = qs.toString();
  return query ? `${base}?${query}` : base;
}

export function MatrixTable({
  matrix,
  runId,
  decisions,
  filter,
  initialSelected = null,
  title,
}: {
  matrix: Matrix;
  runId: string;
  decisions: DecisionView;
  filter?: MatrixFilter;
  initialSelected?: string | null;
  title?: string;
}) {
  const t = useTranslations("matrix");
  const td = useTranslations("decisions");
  const ui = useTranslations("ui");
  const { setDrawerOpen } = useRunShell();
  const lastSelectedIdRef = useRef<string | null>(initialSelected);

  const [activeCoverage, setActiveCoverage] = useState<CoverageBadgeKey | undefined>(
    filter?.coverage,
  );
  const [activeStatus, setActiveStatus] = useState<Proposal["state"] | undefined>(
    decisions.proposals !== undefined ? filter?.status : undefined,
  );
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected);
  const [searchQuery, setSearchQuery] = useState("");
  useEffect(() => {
    if (selectedId !== null) lastSelectedIdRef.current = selectedId;
  }, [selectedId]);
  const [legendOpen, setLegendOpen] = useState(false);

  // Dirty-form guard state
  const [isFormDirty, setIsFormDirty] = useState(false);
  const [pendingTargetId, setPendingTargetId] = useState<string | null | undefined>(undefined);
  const [pendingFilter, setPendingFilter] = useState<
    | { coverage: CoverageBadgeKey | undefined; status: Proposal["state"] | undefined; search: string }
    | undefined
  >(undefined);

  const byRequirement = useMemo(
    () =>
      new Map(
        (decisions.proposals ?? [])
          .filter((p) => p.kind === "coverage")
          .map((p) => [p.requirement, p] as const),
      ),
    [decisions.proposals],
  );

  const decided = decisions.proposals !== undefined;
  const trimmedSearch = searchQuery.trim().toLowerCase();
  const isFiltered =
    activeCoverage !== undefined || activeStatus !== undefined || trimmedSearch !== "";

  const matchesMatrixFilters = useCallback(
    (
      row: Matrix["requirements"][number],
      cov: CoverageBadgeKey | undefined,
      st: Proposal["state"] | undefined,
      q: string,
    ) => {
      if (cov !== undefined && (row.coverage ?? "none") !== cov) return false;
      if (st !== undefined) {
        const state = byRequirement.get(row.id)?.state ?? "undecided";
        if (state !== st) return false;
      }
      const norm = q.trim().toLowerCase();
      if (norm !== "") {
        return row.id.toLowerCase().includes(norm) || row.text.toLowerCase().includes(norm);
      }
      return true;
    },
    [byRequirement],
  );

  const filteredRows = useMemo(
    () =>
      matrix.requirements.filter((row) =>
        matchesMatrixFilters(row, activeCoverage, activeStatus, searchQuery),
      ),
    [matrix.requirements, activeCoverage, activeStatus, searchQuery, matchesMatrixFilters],
  );

  const base = `/runs/${encodeURIComponent(runId)}`;

  const syncUrl = useCallback(
    (
      cov: CoverageBadgeKey | undefined,
      st: Proposal["state"] | undefined,
      sel: string | null,
    ) => {
      if (typeof window === "undefined") return;
      const next = buildMatrixUrl(base, cov, st, sel);
      window.history.replaceState(null, "", next);
    },
    [base],
  );

  // Wire drawer open/close state with RunShellContext so left sidebar auto-collapses below 1440px
  useEffect(() => {
    setDrawerOpen(selectedId !== null);
    return () => setDrawerOpen(false);
  }, [selectedId, setDrawerOpen]);

  useEffect(() => {
    if (!selectedId || typeof document === "undefined") return;
    const el = document.getElementById(selectedId);
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest" });
    }
  }, [selectedId]);

  const applySelection = useCallback(
    (nextId: string | null) => {
      setSelectedId(nextId);
      setIsFormDirty(false);
      setPendingTargetId(undefined);
      syncUrl(activeCoverage, activeStatus, nextId);
    },
    [activeCoverage, activeStatus, syncUrl],
  );

  const requestSelection = useCallback(
    (nextId: string | null) => {
      if (nextId === selectedId) return;
      if (selectedId !== null && isFormDirty) {
        setPendingTargetId(nextId);
        return;
      }
      applySelection(nextId);
    },
    [selectedId, isFormDirty, applySelection],
  );

  const commitFilters = useCallback(
    (
      cov: CoverageBadgeKey | undefined,
      st: Proposal["state"] | undefined,
      nextSearch: string,
      closeSelection = false,
    ) => {
      const nextStatus = decided ? st : undefined;
      const nextSel = closeSelection ? null : selectedId;
      setActiveCoverage(cov);
      setActiveStatus(nextStatus);
      setSearchQuery(nextSearch);
      if (closeSelection) {
        setSelectedId(null);
        setIsFormDirty(false);
      }
      setPendingFilter(undefined);
      syncUrl(cov, nextStatus, nextSel);
    },
    [decided, selectedId, syncUrl],
  );

  const applyFilters = useCallback(
    (
      cov: CoverageBadgeKey | undefined,
      st: Proposal["state"] | undefined,
      nextSearch: string = searchQuery,
    ) => {
      const nextStatus = decided ? st : undefined;
      if (selectedId !== null) {
        const currentRow = matrix.requirements.find((r) => r.id === selectedId);
        const staysVisible =
          currentRow !== undefined &&
          matchesMatrixFilters(currentRow, cov, nextStatus, nextSearch);
        if (!staysVisible && isFormDirty) {
          setPendingFilter({ coverage: cov, status: nextStatus, search: nextSearch });
          return;
        }
        if (!staysVisible) {
          commitFilters(cov, nextStatus, nextSearch, true);
          return;
        }
      }
      commitFilters(cov, nextStatus, nextSearch, false);
    },
    [decided, selectedId, searchQuery, matrix.requirements, matchesMatrixFilters, isFormDirty, commitFilters],
  );

  const selectedIndex = useMemo(
    () => (selectedId ? filteredRows.findIndex((r) => r.id === selectedId) : -1),
    [filteredRows, selectedId],
  );
  const selectedRow =
    selectedId !== null
      ? (filteredRows.find((r) => r.id === selectedId) ??
        matrix.requirements.find((r) => r.id === selectedId) ??
        null)
      : null;

  const rowIds = useMemo(() => filteredRows.map((r) => r.id), [filteredRows]);

  useTriageKeyboardNav({
    items: rowIds,
    selectedId,
    onSelect: requestSelection,
  });

  const countsByClass = useMemo(() => {
    const map = new Map<CoverageBadgeKey, number>();
    for (const r of matrix.requirements) {
      const k: CoverageBadgeKey = r.coverage ?? "none";
      map.set(k, (map.get(k) ?? 0) + 1);
    }
    return map;
  }, [matrix.requirements]);

  const qs = new URLSearchParams();
  if (activeCoverage) qs.set("coverage", activeCoverage);
  if (activeStatus) qs.set("status", activeStatus);
  const returnQuery = qs.toString() || undefined;

  return (
    <div className="space-y-2.5">
      {(title || decisions.counts) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {title && <h1 className="m-0 text-lg font-bold text-ink">{title}</h1>}
          <DecisionCountsSummary
            counts={decisions.counts}
            kinds={["coverage", "test_step"]}
            progressKinds={["coverage"]}
          />
        </div>
      )}

      <DecisionNoticeBanner view={decisions} />

      {/* Consolidated single toolbar: Semua + 6 coverage class toggles on left; status filter, reset, count, not-read & legend on right */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            aria-pressed={!isFiltered}
            onClick={() => applyFilters(undefined, undefined, "")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-semibold transition-colors ${
              !isFiltered
                ? "border-accent bg-accent-soft text-accent"
                : "border-border bg-canvas text-ink-muted hover:bg-sunken hover:text-ink"
            }`}
          >
            <span>{t("filterBlockers.all")}</span>
            <span className="tabular-nums">{matrix.requirements.length}</span>
          </button>
          <ul
            aria-label={t("summaryTitle")}
            className="m-0 flex list-none flex-wrap items-center gap-1 p-0"
          >
            {RISK.map((k) => {
              const count = countsByClass.get(k) ?? 0;
              const active = activeCoverage === k;
              return (
                <li key={k}>
                  <button
                    type="button"
                    aria-pressed={active}
                    onClick={() => applyFilters(active ? undefined : k, activeStatus)}
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-md border px-1.5 py-0.5 transition-colors ${
                      active
                        ? "border-accent bg-accent-soft"
                        : count === 0
                          ? "border-border bg-sunken text-ink-muted hover:bg-canvas"
                          : "border-transparent hover:bg-sunken"
                    }`}
                  >
                    <span
                      className={`text-xs font-bold tabular-nums ${
                        count === 0 && !active ? "text-ink-muted" : "text-ink"
                      }`}
                    >
                      {count}
                    </span>
                    <CoverageStatusBadge coverage={k} size="xs" />
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <input
            type="search"
            aria-label={t("searchLabel")}
            placeholder={t("searchPlaceholder")}
            value={searchQuery}
            onChange={(e) => applyFilters(activeCoverage, activeStatus, e.target.value)}
            className={`h-7 w-44 py-0 text-xs ${FIELD_BASE_CLASS}`}
          />
          {decided && (
            <label className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted">
              <span>{t("filterStatusLabel")}</span>
              <select
                aria-label={t("filterStatus")}
                value={activeStatus ?? ""}
                onChange={(e) => {
                  const val = e.target.value as Proposal["state"] | "";
                  applyFilters(activeCoverage, val === "" ? undefined : val, searchQuery);
                }}
                className={`h-7 py-0 text-xs ${FIELD_BASE_CLASS}`}
              >
                <option value="">{t("filterAll")}</option>
                {STATES.map((st) => (
                  <option key={st} value={st}>
                    {td(`states.${st}`)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {isFiltered && (
            <>
              <button
                type="button"
                onClick={() => applyFilters(undefined, undefined, "")}
                className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-md border border-border bg-surface px-2 text-xs font-medium text-ink-muted hover:bg-sunken hover:text-ink"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                <span>{t("filterReset")}</span>
              </button>
              <span className="text-xs text-ink-muted tabular-nums">
                {t("filterCount", {
                  shown: filteredRows.length,
                  total: matrix.requirements.length,
                })}
              </span>
            </>
          )}
          {matrix.not_read.length > 0 && (
            <a
              href="#matrix-not-read"
              className="inline-flex items-center gap-1 rounded border border-warn-edge bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn no-underline hover:opacity-85 tabular-nums"
            >
              <FileWarning className="h-3 w-3 shrink-0" aria-hidden="true" />
              <span>{t("notReadJump", { count: matrix.not_read.length })}</span>
            </a>
          )}
          <button
            type="button"
            aria-expanded={legendOpen}
            onClick={() => setLegendOpen((o) => !o)}
            className="inline-flex cursor-pointer items-center gap-1 rounded border border-border bg-canvas px-2 py-0.5 text-[11px] font-medium text-ink-muted hover:bg-sunken hover:text-ink"
          >
            <span>{t("legendTitle")}</span>
            <ChevronDown
              className={`h-3 w-3 transition-transform ${legendOpen ? "rotate-180" : ""}`}
              aria-hidden="true"
            />
          </button>
        </div>
      </div>

      {legendOpen && (
        <dl className="m-0 grid grid-cols-1 gap-2 rounded-lg border border-border bg-surface p-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
          {RISK.map((k) => (
            <div key={k} className="flex items-start gap-2">
              <dt className="shrink-0">
                <CoverageStatusBadge coverage={k} size="xs" />
              </dt>
              <dd className="m-0 text-ink-muted">{t(`help.${k}`)}</dd>
            </div>
          ))}
        </dl>
      )}

      {/* Opsi A 4-column compact table */}
      {filteredRows.length === 0 && isFiltered ? (
        <div className="space-y-2 rounded-lg border border-border bg-surface p-8 text-center text-xs text-ink-muted">
          <p className="m-0">{t("filterEmpty")}</p>
          <button
            type="button"
            onClick={() => applyFilters(undefined, undefined, "")}
            className="cursor-pointer font-semibold text-accent hover:underline"
          >
            {ui("resetFilter")}
          </button>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-xs">
          <table className="w-full min-w-[640px] border-collapse text-left text-xs leading-5">
            <thead>
              <tr className="border-b border-border bg-sunken/70 text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                <th scope="col" className="w-[33%] px-3 py-2">
                  {t("requirement")}
                </th>
                <th scope="col" className="w-[35%] px-3 py-2">
                  {t("disyaratkan")} / {t("teramati")}
                </th>
                <th scope="col" className="w-[16%] px-3 py-2">
                  {t("coverage")}
                </th>
                <th scope="col" className="w-[16%] px-3 py-2">
                  {td("column")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {filteredRows.map((row) => {
                const proposal = byRequirement.get(row.id);
                const proposed: CoverageBadgeKey = row.coverage ?? "none";
                const current = proposal?.state === "decided" ? proposal.decisions[0] : undefined;
                const decidedClass: CoverageClass | null | undefined =
                  current?.decision === "edited" ? current.coverage : null;
                const isSelected = selectedId === row.id;
                const badgeState =
                  proposal?.state === "decided" && current ? current.decision : proposal?.state;

                return (
                  <tr
                    key={row.id}
                    id={row.id}
                    data-testid={row.id}
                    className={`group transition-colors ${
                      isSelected
                        ? "bg-accent-soft shadow-[inset_3px_0_0_var(--color-accent)]"
                        : "hover:bg-sunken/40"
                    }`}
                  >
                    <td className="px-3 py-2 align-middle">
                      <div className="flex flex-col gap-0.5">
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => requestSelection(row.id)}
                            aria-expanded={isSelected}
                            aria-label={row.id}
                            className="w-fit cursor-pointer rounded text-left text-xs font-bold whitespace-nowrap text-accent tabular-nums underline decoration-accent/40 underline-offset-2 hover:text-accent-hover hover:decoration-accent"
                          >
                            {row.id}
                          </button>
                          <span
                            aria-hidden="true"
                            className="text-[11px] font-medium text-accent opacity-0 transition-opacity group-hover:opacity-100"
                          >
                            {t("inspectRow")} →
                          </span>
                        </div>
                        <p className="m-0 line-clamp-1 text-xs text-ink" title={row.text}>
                          {row.text}
                        </p>
                        {(row.site_only === true || row.transport_sensitive === true) && (
                          <div className="flex flex-wrap items-center gap-1 pt-0.5">
                            {row.site_only === true && (
                              <span
                                title={t("gmpFlags.siteOnlyNote")}
                                className="inline-flex items-center gap-1 rounded border border-info-edge bg-info-soft px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap text-info"
                              >
                                <MapPin className="h-2.5 w-2.5 shrink-0" aria-hidden="true" />
                                <span>{t("gmpFlags.siteOnlyShort")}</span>
                              </span>
                            )}
                            {row.transport_sensitive === true && (
                              <span
                                title={t("gmpFlags.transportSensitiveNote")}
                                className="inline-flex items-center gap-1 rounded border border-warn-edge bg-warn-soft px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap text-warn"
                              >
                                <Truck className="h-2.5 w-2.5 shrink-0" aria-hidden="true" />
                                <span>{t("gmpFlags.transportSensitiveShort")}</span>
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2 align-middle">
                      <RequiredObservedUnit row={row} runId={runId} variant="compact" />
                    </td>
                    <td className="px-3 py-2 align-middle">
                      <div className="flex flex-wrap items-center gap-1">
                        <CoverageStatusBadge coverage={proposed} size="xs" />
                        {decidedClass != null && (
                          <>
                            <span aria-hidden="true" className="text-xs text-ink-muted">
                              →
                            </span>
                            <span className="sr-only">{t("decidedClass")}</span>
                            <CoverageStatusBadge coverage={decidedClass} size="xs" />
                          </>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2 align-middle">
                      {badgeState !== undefined ? (
                        <DecisionStateBadge state={badgeState} />
                      ) : (
                        <span className="text-xs text-ink-muted">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Preserved matrix.not_read panel */}
      {matrix.not_read.length > 0 && (
        <section id="matrix-not-read" className="rounded-lg border border-warn-edge bg-warn-soft p-4">
          <div className="flex items-center gap-2 text-sm font-bold text-warn">
            <FileWarning className="h-4 w-4 shrink-0" aria-hidden="true" />
            <h2 className="m-0 text-sm font-bold text-warn">{t("notRead")}</h2>
          </div>
          <ul className="mt-2 mb-0 list-disc space-y-1 pl-5 text-xs text-ink">
            {matrix.not_read.map((d) => (
              <li key={`${d.doc_id}/${d.rev}`} className="tabular-nums">
                {d.doc_id} rev {d.rev} (
                {ui.has(`formats.${d.format}` as Parameters<typeof ui.has>[0])
                  ? ui(`formats.${d.format}` as Parameters<typeof ui>[0])
                  : d.format}
                )
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Slide-over drawer */}
      <MatrixDrawer
        row={selectedRow}
        proposal={selectedRow ? byRequirement.get(selectedRow.id) : undefined}
        runId={runId}
        decisions={decisions}
        returnQuery={returnQuery}
        open={selectedRow !== null}
        rowIndex={selectedIndex}
        totalRows={filteredRows.length}
        dirtyPrompt={pendingTargetId !== undefined || pendingFilter !== undefined}
        onClose={() => requestSelection(null)}
        onCloseAutoFocus={(event) => {
          const targetId = lastSelectedIdRef.current;
          if (!targetId) return;
          const btn = document.getElementById(targetId)?.querySelector("button");
          if (btn instanceof HTMLElement) {
            event.preventDefault();
            btn.focus();
          }
        }}
        onPrev={() => {
          if (selectedIndex > 0) {
            const prev = filteredRows[selectedIndex - 1];
            if (prev) requestSelection(prev.id);
          }
        }}
        onNext={() => {
          if (selectedIndex >= 0 && selectedIndex < filteredRows.length - 1) {
            const next = filteredRows[selectedIndex + 1];
            if (next) requestSelection(next.id);
          }
        }}
        onDirtyChange={setIsFormDirty}
        onDiscardAndProceed={() => {
          if (pendingTargetId !== undefined) {
            applySelection(pendingTargetId);
          } else if (pendingFilter !== undefined) {
            commitFilters(pendingFilter.coverage, pendingFilter.status, pendingFilter.search, true);
          }
        }}
        onCancelProceed={() => {
          setPendingTargetId(undefined);
          setPendingFilter(undefined);
        }}
      />
    </div>
  );
}
