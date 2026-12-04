"use client";

import { CheckCircle2, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";

import type { Cite, DraftFindingView, DraftTestStep, ProtocolDraftView as Draft } from "@/api/client";
import type { DecisionView } from "@/components/Decisions";
import { FindingDecisionPanel } from "@/components/FindingDecisionPanel";
import { formatPrinted } from "@/components/formatPrinted";
import {
  localizeDraftFindingDetail,
  localizeDropReason,
  localizeFindingType,
  localizeNotComparedReason,
} from "@/components/localizeReasons";
import { formatStepLabel } from "@/components/RequiredObservedUnit";
import { DirtyGuardBanner } from "@/components/ui/DirtyGuardBanner";
import { Drawer } from "@/components/ui/Drawer";
import { DrawerNavHeader } from "@/components/ui/DrawerNavHeader";
import { EvidenceLabelPill } from "@/components/ui/EvidenceLabelPill";
import { PdfCitationButton } from "@/components/ui/PdfCitationModal";

type T = ReturnType<typeof useTranslations<"draft">>;
type VendorDoc = Draft["vendor_documents"][number];
type Comparator = DraftTestStep["traced"][number]["comparators"][number];

export { formatPrinted };

/** A citation into the draft: opens the PDF citation modal at the cited page. */
export function DraftCite({ cite, runId }: { cite: Cite; runId: string }) {
  return <PdfCitationButton runId={runId} cite={cite} compact />;
}

/** A citation: opens the PDF citation modal for both draft and corpus documents. */
export function AnyCite({
  cite,
  runId,
  draftDoc,
}: {
  cite: Cite;
  runId: string;
  draftDoc: string;
}) {
  return cite.doc === draftDoc ? (
    <DraftCite cite={cite} runId={runId} />
  ) : (
    <PdfCitationButton runId={runId} cite={cite} compact />
  );
}

function Facts({
  step,
  of,
  runId,
}: {
  step: DraftTestStep;
  of: (c: Comparator) => boolean;
  runId: string;
}) {
  const many = step.traced.length > 1;
  const facts = step.traced.flatMap((tr) =>
    tr.comparators
      .filter(of)
      .flatMap((c) => c.facts.map((f) => ({ requirement: tr.requirement, c, f }))),
  );
  return (
    <ul className="m-0 mt-1 list-none space-y-1.5 pl-3">
      {facts.map(({ requirement, c, f }) => (
        <li
          key={`${requirement}/${c.doc}/${f.name}/${f.citation.quote}`}
          className="flex flex-wrap items-center gap-1.5 text-xs text-ink"
        >
          <span>
            {many && <span className="font-mono font-semibold">{requirement} </span>}
            <span className="font-medium">{f.name}:</span> {f.printed}
          </span>
          <PdfCitationButton runId={runId} cite={f.citation} compact />
        </li>
      ))}
    </ul>
  );
}

function DrawerComparators({
  t,
  step,
  vendorDocs,
  runId,
}: {
  t: T;
  step: DraftTestStep;
  vendorDocs: readonly VendorDoc[];
  runId: string;
}) {
  const same = (d: { doc: string; rev: number }) => (c: Comparator) =>
    c.doc === d.doc && c.rev === d.rev;
  const listed = (c: Comparator) => vendorDocs.some((d) => same(d)(c));
  const others = [
    ...new Map(
      step.traced.flatMap((tr) =>
        tr.comparators.filter((c) => !listed(c)).map((c) => [`${c.doc}/${c.rev}`, c] as const),
      ),
    ).values(),
  ];

  if (vendorDocs.length === 0 && others.length === 0) {
    return <p className="m-0 text-xs text-ink-muted">{t("noComparators")}</p>;
  }

  const docsWithFacts = vendorDocs.filter((d) =>
    step.traced.some((tr) => tr.comparators.some((c) => same(d)(c) && c.facts.length > 0)),
  );
  const docsWithoutFacts = vendorDocs.filter(
    (d) => !step.traced.some((tr) => tr.comparators.some((c) => same(d)(c) && c.facts.length > 0)),
  );

  return (
    <ul className="m-0 list-none space-y-2 p-0">
      {docsWithFacts.map((d) => (
        <li key={`${d.doc}/${d.rev}`} className="rounded-md border border-border bg-sunken p-2.5 text-xs">
          <div className="font-semibold text-ink">
            {formatStepLabel(t(`vendorKinds.${d.kind}`), d.doc)}:
          </div>
          <Facts step={step} of={same(d)} runId={runId} />
        </li>
      ))}
      {others.map((c) => (
        <li key={`${c.doc}/${c.rev}`} className="rounded-md border border-border bg-sunken p-2.5 text-xs">
          <div className="font-semibold text-ink">
            {formatStepLabel(t(`comparatorKinds.${c.kind}`), c.doc)}:
          </div>
          <Facts step={step} of={same(c)} runId={runId} />
        </li>
      ))}
      {docsWithoutFacts.length > 0 && (
        <li className="rounded-md border border-border bg-sunken/50 px-2.5 py-2 text-xs text-ink-muted">
          {docsWithoutFacts
            .map((d) => formatStepLabel(t(`vendorKinds.${d.kind}`), d.doc))
            .join(" · ")}
          : {t("noComparators")}
        </li>
      )}
    </ul>
  );
}

export function DraftStepDrawer({
  step,
  findings,
  vendorDocs,
  draftDoc,
  runId,
  decisions,
  open,
  stepIndex,
  totalSteps,
  dirtyPrompt,
  onClose,
  onPrev,
  onNext,
  onDirtyChange,
  onDiscardAndProceed,
  onCancelProceed,
  onCloseAutoFocus,
}: {
  step: DraftTestStep | null;
  findings: readonly DraftFindingView[];
  vendorDocs: readonly VendorDoc[];
  draftDoc: string;
  runId: string;
  decisions: DecisionView;
  open: boolean;
  stepIndex: number;
  totalSteps: number;
  dirtyPrompt: boolean;
  onClose: () => void;
  onPrev: () => void;
  onNext: () => void;
  onDirtyChange: (dirty: boolean) => void;
  onDiscardAndProceed: () => void;
  onCancelProceed: () => void;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  const t = useTranslations("draft");
  const ui = useTranslations("ui");

  if (!step) {
    return (
      <Drawer open={false} onOpenChange={() => {}} onCloseAutoFocus={onCloseAutoFocus} title="">
        {null}
      </Drawer>
    );
  }

  return (
    <Drawer
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose();
      }}
      onCloseAutoFocus={onCloseAutoFocus}
      title={step.id}
      description={
        step.requirements.length > 0
          ? t("tracesTo", { requirements: step.requirements.join(", ") })
          : undefined
      }
      headerExtra={
        <DrawerNavHeader
          index={stepIndex}
          total={totalSteps}
          prevLabel={t("drawer.prev")}
          nextLabel={t("drawer.next")}
          positionLabel={t("drawer.position", { current: stepIndex + 1, total: totalSteps })}
          onPrev={onPrev}
          onNext={onNext}
        />
      }
    >
      <div className="space-y-4">
        {dirtyPrompt && (
          <DirtyGuardBanner
            message={t("drawer.dirtyWarning")}
            discardLabel={t("drawer.discardChanges")}
            keepLabel={t("drawer.keepEditing")}
            onDiscard={onDiscardAndProceed}
            onKeep={onCancelProceed}
          />
        )}

        {/* Acceptance criteria */}
        <section className="space-y-2 rounded-lg border border-border bg-sunken p-3.5">
          <h3 className="m-0 text-xs font-bold tracking-wide text-ink-muted uppercase">
            {t("ac")}
          </h3>
          {step.acceptance === null ? (
            <p className="m-0 text-xs font-medium text-warn">
              {t("notRead", { reason: step.not_read ? localizeDropReason(ui, step.not_read) : "" })}
            </p>
          ) : (
            <div className="space-y-1.5">
              <div className="text-sm font-semibold text-ink">{step.acceptance.printed}</div>
              {step.acceptance.value === null && (
                <div className="text-xs text-ink-muted">{t("notParsed")}</div>
              )}
              <DraftCite cite={step.acceptance.citation} runId={runId} />
            </div>
          )}
        </section>

        {/* Traced URS requirements */}
        {step.acceptance !== null && (
          <section className="space-y-2.5 rounded-lg border border-border bg-surface p-3.5">
            <h3 className="m-0 text-xs font-bold tracking-wide text-ink-muted uppercase">
              {t("urs")}
            </h3>
            {step.traced.length === 0 && step.not_compared && (
              <p className="m-0 text-xs text-warn">
                {t("notComparedBecause", {
                  reason: localizeNotComparedReason(ui, step.not_compared),
                })}
              </p>
            )}
            <ul className="m-0 list-none space-y-2.5 p-0">
              {step.traced.map((tr) => (
                <li
                  key={tr.requirement}
                  className="space-y-1.5 rounded-md border border-border bg-sunken p-2.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-bold text-ink tabular-nums">
                      {tr.requirement}
                    </span>
                    {tr.compared ? (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                          tr.deviates
                            ? "border-fail-edge bg-fail-soft text-fail"
                            : "border-pass-edge bg-pass-soft text-pass"
                        }`}
                      >
                        {tr.deviates ? (
                          <XCircle className="h-3 w-3 shrink-0" aria-hidden="true" />
                        ) : (
                          <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                        )}
                        <span>{t(tr.deviates ? "deviates" : "within")}</span>
                      </span>
                    ) : (
                      tr.not_compared && (
                        <span className="rounded-full border border-warn-edge bg-warn-soft px-2 py-0.5 text-[11px] font-medium text-warn">
                          {t("notComparedBecause", {
                            reason: localizeNotComparedReason(ui, tr.not_compared),
                          })}
                        </span>
                      )
                    )}
                  </div>
                  {tr.urs_limit && (
                    <div className="font-medium text-ink tabular-nums">
                      {formatPrinted(t, tr.urs_limit)}
                    </div>
                  )}
                  {tr.not_parsed && (
                    <div className="text-ink-muted">
                      {t("ursNotRead", { reason: localizeNotComparedReason(ui, tr.not_parsed) })}
                    </div>
                  )}
                  {tr.citation && (
                    <div>
                      <PdfCitationButton runId={runId} cite={tr.citation} compact />
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* Comparators */}
        {step.acceptance !== null && (
          <section className="space-y-2.5 border-t border-border pt-4">
            <h3 className="m-0 text-xs font-bold tracking-wide text-ink-muted uppercase">
              {t("comparators")}
            </h3>
            <DrawerComparators t={t} step={step} vendorDocs={vendorDocs} runId={runId} />
          </section>
        )}

        {/* Step findings & decisions */}
        <section className="space-y-3 border-t border-border pt-4">
          <h3 className="m-0 text-xs font-bold tracking-wide text-ink-muted uppercase">
            {t("findings")}
          </h3>
          {findings.length === 0 ? (
            <p className="m-0 rounded-md bg-sunken p-3 text-xs text-ink-muted">
              {t("noFinding")}
            </p>
          ) : (
            findings.map((f, i) => (
              <div
                key={`${f.finding.requirement}/${i}`}
                className="space-y-3 rounded-md border-l-2 border-fail bg-sunken/60 p-3"
              >
                <div className="space-y-1">
                  <div className="text-xs font-bold text-fail">
                    {localizeFindingType(ui, f.finding.type)}
                  </div>
                  {f.finding.label && (
                    <div>
                      <EvidenceLabelPill kind="notReviewed">{t("notReviewed")}</EvidenceLabelPill>
                    </div>
                  )}
                  <p className="m-0 text-xs leading-relaxed text-ink">
                    {localizeDraftFindingDetail(ui, t, f.finding)}
                  </p>
                </div>
                <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
                  {f.finding.citations.map((c) => (
                    <li key={`${c.doc}/${c.rev}/${c.page}/${c.quote}`}>
                      <AnyCite cite={c} runId={runId} draftDoc={draftDoc} />
                    </li>
                  ))}
                </ul>
                {f.proposal && (
                  <FindingDecisionPanel
                    key={`${step.id}-${f.proposal.id}-${f.proposal.state}-${f.proposal.decisions[0]?.id ?? 0}`}
                    proposal={f.proposal}
                    runId={runId}
                    screen="draft"
                    access={decisions.access}
                    embedded
                    onDirtyChange={onDirtyChange}
                  />
                )}
              </div>
            ))
          )}
        </section>
      </div>
    </Drawer>
  );
}
