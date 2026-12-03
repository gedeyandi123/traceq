"use client";

import { Upload } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";

import type { VaultView } from "@/api/client";
import { Alert } from "@/components/ui/Alert";
import { FieldInput, FieldSelect } from "@/components/ui/FormControls";
import { Button, SectionHeading } from "@/components/ui/ui";
import { formatMegabytes } from "@/lib/formatNumber";

import {
  DOC_TYPES,
  contentTypeForFile,
  formatBytes,
  isDocxFile,
  problemOfStatus,
  suggestDocId,
  type DocType,
  type QueuedFile,
  type UploadProblem,
} from "./vaultHelpers";

interface VaultUploadFormProps {
  vault: VaultView;
  onUploaded: () => Promise<void>;
}

/** Reference document upload form with client-side validation and multi-file retry queue. */
export function VaultUploadForm({ vault, onUploaded }: VaultUploadFormProps) {
  const t = useTranslations("vault");

  const fileInputRef = useRef<HTMLInputElement>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);
  const autoSuggestedDocIdRef = useRef<string | null>(null);
  const [docType, setDocType] = useState<DocType>("urs");
  const [language, setLanguage] = useState<"id" | "en">("id");
  const [docId, setDocId] = useState("");
  const [rev, setRev] = useState("0");
  const [forceOcr, setForceOcr] = useState(false);
  const [queuedFiles, setQueuedFiles] = useState<QueuedFile[]>([]);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadProblem, setUploadProblem] = useState<UploadProblem | null>(null);

  useEffect(() => {
    return () => {
      uploadAbortRef.current?.abort();
    };
  }, []);

  function nextRevFor(candidateDocId: string): number {
    const existing = vault.documents.find((d) => d.doc_id === candidateDocId);
    return existing ? existing.latest.rev + 1 : 0;
  }

  function handleDocTypeChange(nextType: DocType) {
    setDocType(nextType);
    if (nextType === "urs" || nextType === "vmp") {
      const existing = vault.documents.find((d) => d.doc_type === nextType);
      if (existing) {
        setDocId(existing.doc_id);
        setRev(String(existing.latest.rev + 1));
        autoSuggestedDocIdRef.current = existing.doc_id;
      }
    }
  }

  function handleDocIdChange(nextId: string) {
    autoSuggestedDocIdRef.current = null;
    setDocId(nextId);
    const trimmed = nextId.trim();
    if (trimmed) {
      setRev(String(nextRevFor(trimmed)));
    }
  }

  function handleFilesSelected(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? []);
    setUploadProblem(null);
    if (files.length === 0) {
      setQueuedFiles([]);
      return;
    }
    if (files.some(isDocxFile)) {
      setQueuedFiles([]);
      setUploadProblem("docxRejected");
      e.target.value = "";
      return;
    }
    const invalid = files.some((f) => contentTypeForFile(f) === null);
    if (invalid) {
      setQueuedFiles([]);
      setUploadProblem("unsupportedFile");
      e.target.value = "";
      return;
    }

    const singleton =
      docType === "urs" || docType === "vmp"
        ? vault.documents.find((d) => d.doc_type === docType)
        : undefined;
    const trimmedDocId = docId.trim();
    const isBlankOrAuto = trimmedDocId === "" || trimmedDocId === autoSuggestedDocIdRef.current;

    const mapped: QueuedFile[] = files.map((file, idx) => {
      let suggested: string;
      let suggestedRev: number;
      if (files.length === 1 && singleton && isBlankOrAuto) {
        suggested = singleton.doc_id;
        suggestedRev = singleton.latest.rev + 1;
        autoSuggestedDocIdRef.current = suggested;
      } else if (files.length === 1 && trimmedDocId !== "") {
        suggested = trimmedDocId;
        suggestedRev =
          Number.isInteger(Number(rev)) && Number(rev) >= 0 ? Number(rev) : nextRevFor(suggested);
      } else {
        suggested = suggestDocId(file.name);
        suggestedRev = nextRevFor(suggested);
        if (files.length === 1) {
          autoSuggestedDocIdRef.current = suggested;
        }
      }
      return {
        id: `${file.name}-${file.size}-${idx}`,
        file,
        docId: suggested,
        rev: suggestedRev,
        status: "pending",
      };
    });
    setQueuedFiles(mapped);
    if (mapped.length === 1 && mapped[0]) {
      setDocId(mapped[0].docId);
      setRev(String(mapped[0].rev));
    }
  }

  async function handleUploadSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (uploadBusy) return;
    if (queuedFiles.length === 0) {
      setUploadProblem("unsupportedFile");
      return;
    }
    setUploadBusy(true);
    setUploadProblem(null);

    const parsedSingleRev = Number(rev);
    const candidateItems =
      queuedFiles.length === 1 && queuedFiles[0]
        ? [
            {
              ...queuedFiles[0],
              docId: docId.trim() || queuedFiles[0].docId,
              rev:
                Number.isInteger(parsedSingleRev) && parsedSingleRev >= 0
                  ? parsedSingleRev
                  : queuedFiles[0].rev,
            },
          ]
        : queuedFiles;
    const itemsToUpload = candidateItems.filter((item) => item.status !== "uploaded");
    if (itemsToUpload.length === 0) {
      setUploadBusy(false);
      return;
    }

    const controller = new AbortController();
    uploadAbortRef.current = controller;
    let anyFailed = false;
    for (const item of itemsToUpload) {
      if (controller.signal.aborted) break;
      const contentType = contentTypeForFile(item.file);
      if (!contentType) {
        anyFailed = true;
        setQueuedFiles((prev) =>
          prev.map((q) =>
            q.id === item.id ? { ...q, status: "error", errorKey: "unsupportedFile" } : q,
          ),
        );
        continue;
      }
      const maxBytes = contentType === "application/pdf" ? vault.max_pdf_bytes : vault.max_xlsx_bytes;
      if (item.file.size > maxBytes) {
        anyFailed = true;
        setQueuedFiles((prev) =>
          prev.map((q) => (q.id === item.id ? { ...q, status: "error", errorKey: "tooLarge" } : q)),
        );
        continue;
      }

      setQueuedFiles((prev) =>
        prev.map((q) => (q.id === item.id ? { ...q, status: "uploading", errorKey: undefined } : q)),
      );

      const params = new URLSearchParams({
        doc_type: docType,
        language,
        doc_id: item.docId,
        rev: String(item.rev),
        force_ocr: String(forceOcr && contentType === "application/pdf" && vault.ocr_available),
      });

      try {
        const res = await fetch(
          `/api/equipment/${encodeURIComponent(vault.equipment)}/vault/documents?${params.toString()}`,
          {
            method: "POST",
            headers: { "content-type": contentType },
            body: item.file,
            signal: controller.signal,
          },
        );
        if (controller.signal.aborted) break;
        if (res.status === 201) {
          setQueuedFiles((prev) =>
            prev.map((q) => (q.id === item.id ? { ...q, status: "uploaded" } : q)),
          );
        } else {
          anyFailed = true;
          const errKey = problemOfStatus(res.status);
          setQueuedFiles((prev) =>
            prev.map((q) => (q.id === item.id ? { ...q, status: "error", errorKey: errKey } : q)),
          );
          setUploadProblem(errKey);
        }
      } catch {
        if (controller.signal.aborted) break;
        anyFailed = true;
        setQueuedFiles((prev) =>
          prev.map((q) => (q.id === item.id ? { ...q, status: "error", errorKey: "failed" } : q)),
        );
        setUploadProblem("failed");
      }
    }

    if (uploadAbortRef.current === controller) {
      uploadAbortRef.current = null;
    }
    if (controller.signal.aborted) return;

    await onUploaded();
    if (!anyFailed && fileInputRef.current) {
      fileInputRef.current.value = "";
      setQueuedFiles([]);
      setDocId("");
      setRev("0");
    }
    setUploadBusy(false);
  }

  return (
    <section aria-labelledby="vault-upload-heading" className="space-y-3">
      <SectionHeading
        id="vault-upload-heading"
        title={t("uploadHeading")}
        note={t("uploadLimits", {
          pdfMb: formatMegabytes(vault.max_pdf_bytes),
          xlsxMb: formatMegabytes(vault.max_xlsx_bytes),
          textPages: vault.max_text_pages,
          scanPages: vault.max_scan_pages,
        })}
      />

      <form
        onSubmit={handleUploadSubmit}
        className="space-y-4 rounded-lg border border-border bg-surface p-4 shadow-xs"
      >
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="flex flex-col gap-1 sm:col-span-2">
            <label htmlFor="vault-file-input" className="text-xs font-semibold text-ink">
              {t("fileLabel")}
            </label>
            <input
              id="vault-file-input"
              ref={fileInputRef}
              type="file"
              multiple
              accept=".pdf,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              aria-describedby="vault-file-help"
              onChange={handleFilesSelected}
              disabled={uploadBusy}
              className="w-full min-w-0 rounded-md border border-input-border bg-surface px-2.5 py-1.5 text-sm text-ink file:mr-3 file:rounded file:border-0 file:bg-sunken file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-ink"
            />
            <span id="vault-file-help" className="text-[11px] text-ink-muted">
              {t("fileHelp")}
            </span>
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="vault-doc-type" className="text-xs font-semibold text-ink">
              {t("docTypeLabel")}
            </label>
            <FieldSelect
              id="vault-doc-type"
              value={docType}
              onChange={(e) => handleDocTypeChange(e.target.value as DocType)}
              disabled={uploadBusy}
            >
              {DOC_TYPES.map((dt) => (
                <option key={dt} value={dt}>
                  {t(`docTypes.${dt}`)}
                </option>
              ))}
            </FieldSelect>
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="vault-language" className="text-xs font-semibold text-ink">
              {t("languageLabel")}
            </label>
            <FieldSelect
              id="vault-language"
              value={language}
              onChange={(e) => setLanguage(e.target.value as "id" | "en")}
              disabled={uploadBusy}
            >
              <option value="id">{t("langId")}</option>
              <option value="en">{t("langEn")}</option>
            </FieldSelect>
          </div>
        </div>

        <p className="m-0 text-xs text-ink-muted">{t("docTypeCoverageNote")}</p>

        <div className="grid items-end gap-4 sm:grid-cols-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="vault-doc-id" className="text-xs font-semibold text-ink">
              {t("docIdLabel")}
            </label>
            <FieldInput
              id="vault-doc-id"
              value={docId}
              onChange={(e) => handleDocIdChange(e.target.value)}
              placeholder={t("docIdPlaceholder")}
              disabled={uploadBusy || queuedFiles.length > 1}
            />
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="vault-rev" className="text-xs font-semibold text-ink">
              {t("revLabel")}
            </label>
            <FieldInput
              id="vault-rev"
              type="number"
              min={0}
              value={rev}
              onChange={(e) => setRev(e.target.value)}
              disabled={uploadBusy || queuedFiles.length > 1}
            />
          </div>

          <div className="flex items-center gap-2 pb-1.5">
            <input
              id="vault-force-ocr"
              type="checkbox"
              checked={forceOcr}
              onChange={(e) => setForceOcr(e.target.checked)}
              disabled={!vault.ocr_available || uploadBusy}
              className="h-4 w-4 rounded border-input-border accent-accent"
            />
            <label htmlFor="vault-force-ocr" className="text-xs text-ink">
              {t("forceOcrLabel")}
              {!vault.ocr_available && (
                <span className="ml-1 text-[11px] text-ink-muted">({t("ocrUnavailable")})</span>
              )}
            </label>
          </div>
        </div>

        {queuedFiles.length > 0 && (
          <ul className="m-0 list-none space-y-1.5 rounded-md border border-border bg-sunken/50 p-3">
            {queuedFiles.map((q) => (
              <li
                key={q.id}
                className="flex flex-wrap items-center justify-between gap-2 text-xs"
              >
                <span className="font-medium text-ink">
                  {q.file.name}{" "}
                  <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                    ({q.docId} · Rev {q.rev} · {formatBytes(q.file.size)})
                  </span>
                </span>
                <span className="font-semibold tabular-nums">
                  {q.status === "pending" && (
                    <span className="text-ink-muted">{t("queuePending")}</span>
                  )}
                  {q.status === "uploading" && (
                    <span className="text-warn">{t("queueUploading")}</span>
                  )}
                  {q.status === "uploaded" && (
                    <span className="text-pass">{t("queueUploaded")}</span>
                  )}
                  {q.status === "error" && (
                    <span className="inline-flex items-center gap-2 text-fail">
                      <span>{t(`problem.${q.errorKey ?? "failed"}`)}</span>
                      {!uploadBusy && (
                        <button
                          type="button"
                          onClick={() =>
                            setQueuedFiles((prev) => prev.filter((item) => item.id !== q.id))
                          }
                          className="cursor-pointer rounded border border-border bg-surface px-1.5 py-0.5 text-[11px] font-medium text-ink-muted hover:bg-sunken hover:text-ink"
                        >
                          {t("removeQueued")}
                        </button>
                      )}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}

        <div className="flex justify-end">
          <Button
            variant="primary"
            size="md"
            type="submit"
            disabled={uploadBusy || queuedFiles.length === 0}
          >
            <Upload className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{uploadBusy ? t("uploading") : t("uploadButton")}</span>
          </Button>
        </div>
      </form>

      {uploadProblem !== null && (
        <Alert tone="fail" role="alert" title={t(`problem.${uploadProblem}`)} />
      )}
    </section>
  );
}
