"use client";

import {
  AlertTriangle,
  ArrowRight,
  FileText,
  Pencil,
  Plus,
  Sparkles,
} from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { DemoPresetsView, EquipmentSummary } from "@/api/client";
import { Alert } from "@/components/ui/Alert";
import { FieldInput, FieldTextarea } from "@/components/ui/FormControls";
import { Modal } from "@/components/ui/Modal";
import {
  ExecutionStatusBadge,
  ProtocolStatusBadge,
  RoundStatusBadge,
  TechnicalConclusionBadge,
} from "@/components/ui/StatusBadge";
import { Button, EmptyState, PageHeader, buttonClasses } from "@/components/ui/ui";

type FormErrorKey = "conflict" | "invalid" | "forbidden" | "unauthorized" | "failed";

function errorKeyFromStatus(status: number): FormErrorKey {
  if (status === 409) return "conflict";
  if (status === 422 || status === 400) return "invalid";
  if (status === 403) return "forbidden";
  if (status === 401) return "unauthorized";
  return "failed";
}

/** Equipment Registry (`/` and `/equipment`): lists Equipment with Vault & lifecycle
 * summaries, plus Register/Edit modals and optional Demo Preset quick-load. */
export function EquipmentRegistryView({
  items,
  mayDecide = false,
  canUploadDraft = true,
  demoPreset = null,
}: {
  items: EquipmentSummary[];
  mayDecide?: boolean;
  canUploadDraft?: boolean;
  demoPreset?: DemoPresetsView | null;
}) {
  const t = useTranslations("equipment");
  const router = useRouter();

  // Register modal state
  const [registerOpen, setRegisterOpen] = useState(false);
  const [regTag, setRegTag] = useState("");
  const [regName, setRegName] = useState("");
  const [regCategory, setRegCategory] = useState("");
  const [regNotes, setRegNotes] = useState("");
  const [regBusy, setRegBusy] = useState(false);
  const [regError, setRegError] = useState<FormErrorKey | null>(null);

  // Edit modal state
  const [editing, setEditing] = useState<EquipmentSummary | null>(null);
  const [editName, setEditName] = useState("");
  const [editCategory, setEditCategory] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [editReason, setEditReason] = useState("");
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState<FormErrorKey | null>(null);

  // Demo preset quick-load state
  const [presetBusy, setPresetBusy] = useState(false);
  const [presetError, setPresetError] = useState<FormErrorKey | null>(null);

  function openRegisterModal() {
    setRegTag("");
    setRegName("");
    setRegCategory("");
    setRegNotes("");
    setRegError(null);
    setRegisterOpen(true);
  }

  function openEditModal(eq: EquipmentSummary) {
    setEditing(eq);
    setEditName(eq.name ?? eq.equipment);
    setEditCategory(eq.category ?? "");
    setEditNotes(eq.notes ?? "");
    setEditReason("");
    setEditError(null);
  }

  async function handleRegister(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (regBusy) return;
    const tag = regTag.trim().toUpperCase();
    const name = regName.trim();
    if (!tag || !name) {
      setRegError("invalid");
      return;
    }
    setRegBusy(true);
    setRegError(null);
    try {
      const res = await fetch("/api/equipment", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          tag,
          name,
          category: regCategory.trim() || null,
          notes: regNotes.trim() || null,
        }),
      });
      if (res.ok) {
        setRegisterOpen(false);
        router.refresh();
      } else {
        setRegError(errorKeyFromStatus(res.status));
      }
    } catch {
      setRegError("failed");
    } finally {
      setRegBusy(false);
    }
  }

  async function handleEdit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (editBusy || !editing) return;
    const name = editName.trim();
    const reason = editReason.trim();
    if (!name || !reason) {
      setEditError("invalid");
      return;
    }
    setEditBusy(true);
    setEditError(null);
    try {
      const res = await fetch(`/api/equipment/${encodeURIComponent(editing.equipment)}`, {
        method: "PATCH",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          name,
          category: editCategory.trim() || null,
          notes: editNotes.trim() || null,
          reason,
        }),
      });
      if (res.ok) {
        setEditing(null);
        router.refresh();
      } else {
        setEditError(errorKeyFromStatus(res.status));
      }
    } catch {
      setEditError("failed");
    } finally {
      setEditBusy(false);
    }
  }

  async function handleLoadDemoPreset() {
    if (!demoPreset?.enabled) return;
    setPresetBusy(true);
    setPresetError(null);
    try {
      const res = await fetch(
        `/api/demo/presets/${encodeURIComponent(demoPreset.equipment)}/load-vault`,
        { method: "POST" },
      );
      if (res.ok) {
        router.push(`/equipment/${encodeURIComponent(demoPreset.equipment)}/documents`);
        router.refresh();
      } else {
        setPresetError(errorKeyFromStatus(res.status));
      }
    } catch {
      setPresetError("failed");
    } finally {
      setPresetBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        lead={t("lead")}
        size="home"
        trailing={
          mayDecide && items.length > 0 ? (
            <Button variant="primary" size="md" type="button" onClick={openRegisterModal}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>{t("registerCta")}</span>
            </Button>
          ) : undefined
        }
      />

      {items.length === 0 ? (
        <div className="space-y-4">
          <EmptyState title={t("emptyTitle")}>
            <p className="m-0">{t("empty")}</p>
            {mayDecide ? (
              <div className="mt-4 flex flex-wrap items-center justify-center gap-3">
                <Button variant="primary" size="md" type="button" onClick={openRegisterModal}>
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>{t("registerCta")}</span>
                </Button>
                {demoPreset?.enabled && (
                  <Button
                    variant="secondary"
                    size="md"
                    type="button"
                    disabled={presetBusy}
                    onClick={handleLoadDemoPreset}
                  >
                    <Sparkles className="h-4 w-4 text-accent" aria-hidden="true" />
                    <span>
                      {presetBusy
                        ? t("loadingPreset")
                        : t("loadPresetCta", { equipment: demoPreset.equipment })}
                    </span>
                  </Button>
                )}
              </div>
            ) : (
              <p className="mt-2 mb-0 text-xs text-ink-muted">{t("readOnlyEmptyHint")}</p>
            )}
          </EmptyState>
          {presetError !== null && (
            <Alert tone="fail" role="alert" title={t(`formError.${presetError}`)} />
          )}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-xs">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-border bg-sunken/70 text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                <th scope="col" className="px-4 py-2.5">
                  {t("colEquipment")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colRound")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colProtocol")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colExecution")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colReport")}
                </th>
                <th scope="col" className="px-4 py-2.5">
                  {t("colRequal")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {items.map((eq) => {
                const lr = eq.latest_run;
                const round = eq.latest_round;
                const proto = eq.latest_protocol;
                const exec = eq.latest_execution;
                const rep = eq.latest_qualification_report;
                const docsHref = `/equipment/${encodeURIComponent(eq.equipment)}/documents`;

                return (
                  <tr key={eq.equipment} className="transition-colors hover:bg-sunken/40">
                    <th scope="row" className="px-4 py-3 font-semibold text-ink">
                      <div className="flex flex-col gap-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {lr ? (
                            <Link
                              href={`/runs/${encodeURIComponent(lr.run_id)}`}
                              className="inline-flex items-center gap-1 font-bold text-accent no-underline tabular-nums hover:text-accent-hover hover:underline"
                            >
                              <span>{eq.equipment}</span>
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </Link>
                          ) : (
                            <Link
                              href={docsHref}
                              className="inline-flex items-center gap-1 font-bold text-accent no-underline tabular-nums hover:text-accent-hover hover:underline"
                            >
                              <span>{eq.equipment}</span>
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </Link>
                          )}
                          {eq.name && eq.name !== eq.equipment && (
                            <span className="text-xs font-medium text-ink">{eq.name}</span>
                          )}
                          {eq.category && (
                            <span className="rounded border border-border bg-sunken px-1.5 py-0.5 text-[11px] font-medium text-ink-muted">
                              {eq.category}
                            </span>
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 text-[11px] font-normal text-ink-muted tabular-nums">
                          <span>{t("vaultCount", { count: eq.vault_document_count })}</span>
                          <span aria-hidden="true">·</span>
                          <span>{t("runCount", { count: eq.run_count })}</span>
                          {eq.has_urs && (
                            <span className="rounded-full border border-pass-edge bg-pass-soft px-1.5 py-0.5 text-[11px] font-semibold text-pass">
                              {t("ursReady")}
                            </span>
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 pt-0.5">
                          <Link
                            href={docsHref}
                            className={buttonClasses("soft", "sm", "no-underline")}
                          >
                            <FileText className="h-3 w-3" aria-hidden="true" />
                            <span>
                              {eq.run_count === 0 ? t("manageDocsAndAnalyze") : t("documentsLink")}
                            </span>
                          </Link>
                          {mayDecide && canUploadDraft && (
                            <Link
                              href={`/equipment/${encodeURIComponent(eq.equipment)}/upload`}
                              className="text-[11px] font-semibold text-accent no-underline hover:underline"
                            >
                              {t("uploadLink")}
                            </Link>
                          )}
                          {mayDecide && (
                            <button
                              type="button"
                              aria-label={`${t("editInfo")} ${eq.equipment}`}
                              onClick={() => openEditModal(eq)}
                              className="inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-ink-muted hover:bg-sunken hover:text-ink"
                            >
                              <Pencil className="h-3 w-3" aria-hidden="true" />
                              <span>{t("editInfo")}</span>
                            </button>
                          )}
                        </div>
                      </div>
                    </th>

                    <td className="px-4 py-3 text-xs">
                      {round ? (
                        <Link
                          href={`/runs/${encodeURIComponent(round.run_id)}/rounds`}
                          className="inline-flex items-center no-underline hover:opacity-85"
                        >
                          <RoundStatusBadge status={round.status} roundNumber={round.round_number} />
                        </Link>
                      ) : (
                        <span className="text-ink-muted">—</span>
                      )}
                    </td>

                    <td className="px-4 py-3 text-xs">
                      {proto ? (
                        <Link
                          href={`/runs/${encodeURIComponent(proto.run_id)}/protocol`}
                          className="inline-flex items-center no-underline hover:opacity-85"
                        >
                          <ProtocolStatusBadge status={proto.status} />
                        </Link>
                      ) : (
                        <span className="text-ink-muted">—</span>
                      )}
                    </td>

                    <td className="px-4 py-3 text-xs">
                      {exec ? (
                        <Link
                          href={`/runs/${encodeURIComponent(exec.run_id)}/execution`}
                          className="inline-flex flex-wrap items-center gap-1.5 no-underline hover:opacity-85"
                        >
                          <ExecutionStatusBadge status={exec.status} />
                          {exec.open_deviations > 0 && (
                            <span className="inline-flex items-center gap-1 rounded-full border border-fail-edge bg-fail-soft px-2 py-0.5 text-[11px] font-semibold text-fail tabular-nums">
                              <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
                              <span>{t("openDeviations", { count: exec.open_deviations })}</span>
                            </span>
                          )}
                        </Link>
                      ) : (
                        <span className="text-ink-muted">—</span>
                      )}
                    </td>

                    <td className="px-4 py-3 text-xs">
                      {rep ? (
                        <Link
                          href={`/runs/${encodeURIComponent(rep.run_id)}/report`}
                          className="inline-flex flex-wrap items-center gap-1.5 no-underline hover:opacity-85"
                        >
                          <TechnicalConclusionBadge conclusion={rep.technical_conclusion} size="xs" />
                          <span className="font-mono text-[11px] font-semibold text-ink-muted tabular-nums">
                            Rev {rep.revision_number}
                          </span>
                        </Link>
                      ) : (
                        <span className="text-ink-muted">—</span>
                      )}
                    </td>

                    <td className="px-4 py-3 text-xs whitespace-nowrap text-ink-muted tabular-nums">
                      {rep?.next_requalification_date ?? t("unscheduled")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Register Equipment Modal */}
      <Modal
        open={registerOpen}
        onOpenChange={setRegisterOpen}
        title={t("registerModalTitle")}
        description={t("registerModalDesc")}
      >
        <form id="register-equipment-form" onSubmit={handleRegister} className="space-y-3">
          {regError !== null && (
            <Alert tone="fail" role="alert" title={t(`formError.${regError}`)} />
          )}
          <div className="flex flex-col gap-1">
            <label htmlFor="reg-tag" className="text-xs font-semibold text-ink">
              {t("fieldTag")}
            </label>
            <FieldInput
              id="reg-tag"
              value={regTag}
              onChange={(e) => setRegTag(e.target.value)}
              placeholder={t("fieldTagPlaceholder")}
              aria-describedby="reg-tag-help"
              required
              maxLength={64}
              pattern="[0-9A-Za-z][0-9A-Za-z_-]{0,63}"
            />
            <span id="reg-tag-help" className="text-[11px] text-ink-muted">
              {t("fieldTagHint")}
            </span>
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="reg-name" className="text-xs font-semibold text-ink">
              {t("fieldName")}
            </label>
            <FieldInput
              id="reg-name"
              value={regName}
              onChange={(e) => setRegName(e.target.value)}
              placeholder={t("fieldNamePlaceholder")}
              required
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="reg-category" className="text-xs font-semibold text-ink">
              {t("fieldCategory")}
            </label>
            <FieldInput
              id="reg-category"
              value={regCategory}
              onChange={(e) => setRegCategory(e.target.value)}
              placeholder={t("fieldCategoryPlaceholder")}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="reg-notes" className="text-xs font-semibold text-ink">
              {t("fieldNotes")}
            </label>
            <FieldTextarea
              id="reg-notes"
              rows={2}
              value={regNotes}
              onChange={(e) => setRegNotes(e.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              type="button"
              onClick={() => setRegisterOpen(false)}
            >
              {t("cancel")}
            </Button>
            <Button variant="primary" size="sm" type="submit" disabled={regBusy}>
              {regBusy ? t("saving") : t("registerSubmit")}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Edit Equipment Info Modal */}
      <Modal
        open={editing !== null}
        onOpenChange={(open) => {
          if (!open) setEditing(null);
        }}
        title={t("editModalTitle", { equipment: editing?.equipment ?? "" })}
        description={t("editModalDesc")}
      >
        <form id="edit-equipment-form" onSubmit={handleEdit} className="space-y-3">
          {editError !== null && (
            <Alert tone="fail" role="alert" title={t(`formError.${editError}`)} />
          )}
          <div className="flex flex-col gap-1">
            <label htmlFor="edit-name" className="text-xs font-semibold text-ink">
              {t("fieldName")}
            </label>
            <FieldInput
              id="edit-name"
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              required
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="edit-category" className="text-xs font-semibold text-ink">
              {t("fieldCategory")}
            </label>
            <FieldInput
              id="edit-category"
              value={editCategory}
              onChange={(e) => setEditCategory(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="edit-notes" className="text-xs font-semibold text-ink">
              {t("fieldNotes")}
            </label>
            <FieldTextarea
              id="edit-notes"
              rows={2}
              value={editNotes}
              onChange={(e) => setEditNotes(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="edit-reason" className="text-xs font-semibold text-ink">
              {t("fieldReason")}
            </label>
            <FieldTextarea
              id="edit-reason"
              rows={2}
              value={editReason}
              onChange={(e) => setEditReason(e.target.value)}
              placeholder={t("fieldReasonPlaceholder")}
              required
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" size="sm" type="button" onClick={() => setEditing(null)}>
              {t("cancel")}
            </Button>
            <Button variant="primary" size="sm" type="submit" disabled={editBusy}>
              {editBusy ? t("saving") : t("editSubmit")}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
