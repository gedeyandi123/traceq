"use client";

import {
  ArrowRight,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  FileText,
  Loader2,
  Play,
  ScanText,
  Sparkles,
  Upload,
  XCircle,
} from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";

import type { DemoPresetsView, UploadJobView, VaultView } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import { Alert } from "@/components/ui/Alert";
import { FieldInput, FieldSelect } from "@/components/ui/FormControls";
import { Button, EmptyState, SectionHeading, buttonClasses } from "@/components/ui/ui";

const POLL_MS = 2000;
const MAX_POLL_MS = 30_000;
const BACKOFF = 1.5;
const POLL_DEADLINE_MS = 2_700_000;
const MAX_LOST_TICKS = 5;

const DOC_TYPES = [
  "urs",
  "datasheet",
  "fat",
  "sat",
  "dq_report",
  "risk_assessment",
  "calibration_certificate",
  "material_certificate",
  "vendor_assessment",
  "vmp",
  "sop",
  "other",
] as const;

type DocType = (typeof DOC_TYPES)[number];

type QueuedFile = {
  id: string;
  file: File;
  docId: string;
  rev: number;
  status: "pending" | "uploading" | "uploaded" | "error";
  errorKey?: UploadProblem;
};

type UploadProblem =
  | "docxRejected"
  | "unsupportedFile"
  | "tooLarge"
  | "conflict"
  | "budget"
  | "forbidden"
  | "unauthorized"
  | "invalid"
  | "tooManyRequests"
  | "failed";

const JOB_TONES: Record<UploadJobView["status"], string> = {
  queued: "border-info-edge bg-info-soft text-info",
  running: "border-warn-edge bg-warn-soft text-warn",
  succeeded: "border-pass-edge bg-pass-soft text-pass",
  failed: "border-fail-edge bg-fail-soft text-fail",
};

function problemOfStatus(status: number): UploadProblem {
  if (status === 409) return "conflict";
  if (status === 413) return "tooLarge";
  if (status === 402) return "budget";
  if (status === 403) return "forbidden";
  if (status === 401) return "unauthorized";
  if (status === 429) return "tooManyRequests";
  if (status === 415 || status === 422) return "invalid";
  return "failed";
}

function suggestDocId(filename: string): string {
  const stem = filename.replace(/\.[^.]+$/, "");
  const cleaned = stem.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[^A-Za-z0-9]+/, "");
  return (cleaned || "DOC-1").slice(0, 64);
}

function isDocxFile(file: File): boolean {
  return (
    file.name.toLowerCase().endsWith(".docx") ||
    file.type === "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
  );
}

function contentTypeForFile(file: File): string | null {
  const lower = file.name.toLowerCase();
  if (lower.endsWith(".pdf") || file.type === "application/pdf") {
    return "application/pdf";
  }
  if (
    lower.endsWith(".xlsx") ||
    file.type === "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
  ) {
    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  }
  return null;
}

function formatElapsed(startedAtIso: string | null, fallbackIso: string, nowMs: number): string {
  const base = Date.parse(startedAtIso ?? fallbackIso);
  if (!Number.isFinite(base)) return "00:00";
  const sec = Math.max(0, Math.floor((nowMs - base) / 1000));
  const mm = String(Math.floor(sec / 60)).padStart(2, "0");
  const ss = String(sec % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

function ElapsedTimer({
  startedAt,
  fallback,
}: {
  startedAt: string | null;
  fallback: string;
}) {
  const [nowMs, setNowMs] = useState<number | null>(null);

  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | undefined;
    const start = () => {
      setNowMs(Date.now());
      clearInterval(timer);
      timer = setInterval(() => setNowMs(Date.now()), 1000);
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") {
        clearInterval(timer);
        timer = undefined;
      } else {
        start();
      }
    };
    if (document.visibilityState !== "hidden") start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return (
    <span aria-live="off" className="font-mono text-xs text-ink-muted tabular-nums">
      {nowMs === null ? "--:--" : formatElapsed(startedAt, fallback, nowMs)}
    </span>
  );
}

function vaultChanged(prev: VaultView, next: VaultView): boolean {
  if (
    prev.protocol_locked !== next.protocol_locked ||
    prev.has_urs !== next.has_urs ||
    prev.documents.length !== next.documents.length
  ) {
    return true;
  }
  for (let i = 0; i < prev.documents.length; i += 1) {
    const a = prev.documents[i];
    const b = next.documents[i];
    if (!a || !b || a.doc_id !== b.doc_id || a.latest.rev !== b.latest.rev || a.latest.id !== b.latest.id) {
      return true;
    }
  }
  if (prev.jobs.length !== next.jobs.length) return true;
  for (let i = 0; i < prev.jobs.length; i += 1) {
    const a = prev.jobs[i];
    const b = next.jobs[i];
    if (
      !a ||
      !b ||
      a.id !== b.id ||
      a.status !== b.status ||
      a.run_id !== b.run_id ||
      a.message !== b.message
    ) {
      return true;
    }
  }
  return false;
}

const ID_MB_FORMATTER = new Intl.NumberFormat("id-ID", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const ID_USD_FORMATTER = new Intl.NumberFormat("id-ID", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${ID_MB_FORMATTER.format(bytes / (1024 * 1024))} MB`;
}

function JobStatusIcon({ status }: { status: UploadJobView["status"] }) {
  switch (status) {
    case "queued":
      return <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />;
    case "running":
      return <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />;
    case "succeeded":
      return <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />;
    case "failed":
      return <XCircle className="h-3 w-3 shrink-0" aria-hidden="true" />;
  }
}

/** Reference Document Vault Workbench (`/equipment/[equipment]/documents`). */
export function EquipmentVaultView({
  initial,
  mayDecide,
  demoPreset = null,
  currentUserName = null,
  runCount = 0,
  latestRunId = null,
}: {
  initial: VaultView;
  mayDecide: boolean;
  demoPreset?: DemoPresetsView | null;
  currentUserName?: string | null;
  runCount?: number;
  latestRunId?: string | null;
}) {
  const t = useTranslations("vault");
  const when = useTranslations("decisions");
  const router = useRouter();

  const [vault, setVault] = useState<VaultView>(initial);
  const jobs = vault.jobs;

  // Upload form state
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

  // Analysis & preset state
  const [analyzeBusy, setAnalyzeBusy] = useState(false);
  const [analyzeProblem, setAnalyzeProblem] = useState<UploadProblem | null>(null);
  const [cancellingId, setCancellingId] = useState<number | null>(null);
  const [presetBusy, setPresetBusy] = useState(false);
  const [presetProblem, setPresetProblem] = useState<UploadProblem | null>(null);
  const [pollLost, setPollLost] = useState(false);
  const [pollStopped, setPollStopped] = useState(false);
  const [pollEpoch, setPollEpoch] = useState(0);

  useEffect(() => {
    return () => {
      uploadAbortRef.current?.abort();
    };
  }, []);

  const hasOpenJob = jobs.some((j) => j.status === "queued" || j.status === "running");

  // Poll `/api/equipment/[equipment]/vault` with backoff while any job is queued or running
  useEffect(() => {
    if (!hasOpenJob || pollStopped) return;
    let cancelled = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let abortController: AbortController | null = null;
    let delay = POLL_MS;
    let lostTicks = 0;
    const startedAt = Date.now();

    const stopPoll = () => {
      cancelled = true;
      clearTimeout(timer);
      timer = undefined;
      abortController?.abort();
      setPollStopped(true);
      setPollLost(true);
    };

    const tick = async () => {
      if (cancelled || inFlight) return;
      if (Date.now() - startedAt >= POLL_DEADLINE_MS) {
        stopPoll();
        return;
      }
      if (document.visibilityState === "hidden") return;
      inFlight = true;
      const controller = new AbortController();
      abortController = controller;
      try {
        const res = await fetch(
          `/api/equipment/${encodeURIComponent(vault.equipment)}/vault`,
          { cache: "no-store", signal: controller.signal },
        );
        if (cancelled || controller.signal.aborted) return;
        if (res.status === 401) {
          stopPoll();
          return;
        }
        if (res.ok) {
          const fresh = (await res.json()) as VaultView;
          if (cancelled || controller.signal.aborted) return;
          setVault((prev) => {
            if (vaultChanged(prev, fresh)) {
              delay = POLL_MS;
              return fresh;
            }
            return prev;
          });
          setPollLost(false);
          lostTicks = 0;
          const stillOpen = fresh.jobs.some((j) => j.status === "queued" || j.status === "running");
          if (!stillOpen) {
            return;
          }
        } else {
          lostTicks += 1;
        }
      } catch {
        if (cancelled || controller.signal.aborted) return;
        lostTicks += 1;
      } finally {
        inFlight = false;
        if (abortController === controller) abortController = null;
      }
      if (lostTicks >= MAX_LOST_TICKS) {
        stopPoll();
        return;
      }
      delay = Math.min(delay * BACKOFF, MAX_POLL_MS);
      if (!cancelled) timer = setTimeout(tick, delay);
    };

    const onVisibilityChange = () => {
      if (cancelled) return;
      if (document.visibilityState === "hidden") {
        clearTimeout(timer);
        timer = undefined;
        abortController?.abort();
      } else {
        clearTimeout(timer);
        timer = undefined;
        if (!inFlight) void tick();
      }
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    if (document.visibilityState !== "hidden") timer = setTimeout(tick, delay);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      abortController?.abort();
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [hasOpenJob, pollStopped, pollEpoch, vault.equipment]);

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

  async function refreshVault() {
    try {
      const res = await fetch(
        `/api/equipment/${encodeURIComponent(vault.equipment)}/vault`,
        { cache: "no-store" },
      );
      if (res.ok) {
        setVault((await res.json()) as VaultView);
      }
    } catch {
      // ignore transient refresh failure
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

    await refreshVault();
    if (!anyFailed && fileInputRef.current) {
      fileInputRef.current.value = "";
      setQueuedFiles([]);
      setDocId("");
      setRev("0");
    }
    setUploadBusy(false);
  }

  async function handleAnalyze() {
    if (analyzeBusy) return;
    setAnalyzeBusy(true);
    setAnalyzeProblem(null);
    try {
      const res = await fetch(
        `/api/equipment/${encodeURIComponent(vault.equipment)}/vault/analyze`,
        { method: "POST" },
      );
      if (res.status === 202) {
        setPollStopped(false);
        setPollLost(false);
        setPollEpoch((n) => n + 1);
        await refreshVault();
      } else {
        setAnalyzeProblem(problemOfStatus(res.status));
      }
    } catch {
      setAnalyzeProblem("failed");
    } finally {
      setAnalyzeBusy(false);
    }
  }

  async function handleCancelJob(jobId: number) {
    setCancellingId(jobId);
    setAnalyzeProblem(null);
    try {
      const res = await fetch(`/api/uploads/${jobId}/cancel`, { method: "POST" });
      if (res.ok) {
        await refreshVault();
      } else {
        setAnalyzeProblem(problemOfStatus(res.status));
      }
    } catch {
      setAnalyzeProblem("failed");
    } finally {
      setCancellingId(null);
    }
  }

  async function handleLoadDemoPreset() {
    if (!demoPreset?.enabled || presetBusy) return;
    setPresetBusy(true);
    setPresetProblem(null);
    try {
      const res = await fetch(
        `/api/demo/presets/${encodeURIComponent(demoPreset.equipment)}/load-vault`,
        { method: "POST" },
      );
      if (res.ok) {
        const fresh = (await res.json()) as VaultView;
        if (fresh.equipment === vault.equipment) {
          setVault(fresh);
        } else {
          router.push(`/equipment/${encodeURIComponent(fresh.equipment)}/documents`);
        }
      } else {
        setPresetProblem(problemOfStatus(res.status));
      }
    } catch {
      setPresetProblem("failed");
    } finally {
      setPresetBusy(false);
    }
  }

  const showDemoHelper =
    mayDecide &&
    demoPreset?.enabled === true &&
    (vault.equipment === demoPreset.equipment || vault.documents.length === 0);

  return (
    <div className="space-y-6">
      {/* ADR 0001 Always-visible synthetic-data & Mode Cloud warning */}
      <Alert tone="warn" title={t("cloudTitle")}>
        {t("cloudNotice")}
      </Alert>

      {vault.protocol_locked && (
        <Alert tone="warn" title={t("protocolLockedTitle")}>
          {t("protocolLockedBody")}
        </Alert>
      )}

      {vault.documents.length === 0 && runCount > 0 && (
        <Alert tone="info" title={t("corpusProvenanceTitle")}>
          <div className="space-y-2">
            <p className="m-0">{t("corpusProvenanceBody", { count: runCount })}</p>
            {latestRunId && (
              <div>
                <Link
                  href={`/runs/${encodeURIComponent(latestRunId)}/rounds?tab=documents`}
                  className={buttonClasses("secondary", "sm", "no-underline")}
                >
                  <span>{t("corpusProvenanceCta")}</span>
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>
            )}
          </div>
        </Alert>
      )}

      {/* Demo Preset Helper (shown ONLY when GET /demo/presets reports enabled: true) */}
      {showDemoHelper && demoPreset && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-info-edge bg-info-soft px-4 py-3 text-xs">
          <div className="min-w-0 flex-1 basis-60">
            <p className="m-0 font-semibold text-ink">
              {t("demoPresetTitle", { equipment: demoPreset.equipment })}
            </p>
            <p className="mt-0.5 mb-0 text-ink-muted">
              {t("demoPresetDesc", {
                equipment: demoPreset.equipment,
                count: demoPreset.corpus_document_count,
              })}
            </p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            type="button"
            disabled={presetBusy || vault.protocol_locked}
            onClick={handleLoadDemoPreset}
          >
            <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
            <span>
              {presetBusy
                ? t("loadingPreset")
                : t("loadPresetCta", { equipment: demoPreset.equipment })}
            </span>
          </Button>
        </div>
      )}

      {presetProblem !== null && (
        <Alert tone="fail" role="alert" title={t(`problem.${presetProblem}`)} />
      )}

      {/* Upload Form (qualification-decider only) */}
      {mayDecide && (
        <section aria-labelledby="vault-upload-heading" className="space-y-3">
          <SectionHeading
            id="vault-upload-heading"
            title={t("uploadHeading")}
            note={t("uploadLimits", {
              pdfMb: Math.round(vault.max_pdf_bytes / (1024 * 1024)),
              xlsxMb: Math.round(vault.max_xlsx_bytes / (1024 * 1024)),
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
                    <span className="ml-1 text-[11px] text-ink-muted">
                      ({t("ocrUnavailable")})
                    </span>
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
      )}

      {/* Vault Documents Table */}
      <section aria-labelledby="vault-docs-heading" className="space-y-3">
        <SectionHeading
          id="vault-docs-heading"
          title={t("docsHeading")}
          count={vault.documents.length}
          note={t("docsNote")}
        />

        {vault.documents.length === 0 ? (
          <EmptyState title={t("emptyDocsTitle")}>{t("emptyDocs")}</EmptyState>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-xs">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-sunken/70 text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                  <th scope="col" className="px-4 py-2.5">
                    {t("colDocId")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colDocType")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colFormat")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colRev")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colPages")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colUploadedBy")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {vault.documents.map((group) => {
                  const latest = group.latest;
                  return (
                    <tr key={group.doc_id} className="transition-colors hover:bg-sunken/40">
                      <th scope="row" className="px-4 py-3 font-semibold text-ink">
                        <div className="flex flex-col gap-0.5">
                          <span className="font-mono text-xs font-bold tabular-nums">
                            {group.doc_id}
                          </span>
                          <span className="font-mono text-[11px] font-normal text-ink-muted tabular-nums">
                            {latest.sha256.slice(0, 12)} · {formatBytes(latest.size_bytes)}
                          </span>
                        </div>
                      </th>
                      <td className="px-4 py-3 text-xs">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded border border-border bg-sunken px-2 py-0.5 font-medium text-ink">
                            {t.has(`docTypes.${group.doc_type}` as Parameters<typeof t.has>[0])
                              ? t(`docTypes.${group.doc_type}` as Parameters<typeof t>[0])
                              : group.doc_type}
                          </span>
                          <span className="text-[11px] text-ink-muted uppercase">
                            {group.language}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-ink-muted">
                        <span className="inline-flex items-center gap-1">
                          {latest.format === "xlsx" && (
                            <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          {latest.format === "scan" && (
                            <ScanText className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          {latest.format === "born_digital" && (
                            <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          <span>{t(`formats.${latest.format}`)}</span>
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs tabular-nums">
                        <span className="font-semibold text-ink">Rev {latest.rev}</span>
                        {group.revisions.length > 1 && (
                          <span className="ml-1.5 text-[11px] text-ink-muted">
                            ({t("totalRevisions", { count: group.revisions.length })})
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs text-ink-muted tabular-nums">
                        {t("pagesCount", { count: latest.pages })}
                      </td>
                      <td className="px-4 py-3 text-xs text-ink-muted">
                        <div className="flex flex-col gap-0.5">
                          <span className="text-ink">{latest.uploaded_by}</span>
                          <span className="text-[11px] tabular-nums">
                            {formatWhen(when, latest.at)}
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Analysis Execution & Job Panel */}
      <section aria-labelledby="vault-analysis-heading" className="space-y-3">
        <SectionHeading id="vault-analysis-heading" title={t("analysisHeading")} />

        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface p-4 shadow-xs">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted tabular-nums">
              <span>{t("activeDocsSummary", { count: vault.documents.length })}</span>
              <span aria-hidden="true">·</span>
              <span>
                {t("activePagesSummary", {
                  pages: vault.active_pages,
                  cap: vault.max_run_pages,
                })}
              </span>
            </div>

            <div>
              {vault.replays_at_zero_usd ? (
                <span className="inline-flex items-center rounded-full border border-info-edge bg-info-soft px-2.5 py-0.5 text-xs font-semibold text-info">
                  {t("replayBadge")}
                </span>
              ) : (
                <span className="inline-flex items-center rounded-full border border-border bg-sunken px-2.5 py-0.5 text-xs font-medium text-ink-muted tabular-nums">
                  {t("cloudEstimateBadge", {
                    est: ID_USD_FORMATTER.format(vault.estimated_live_usd),
                    remaining: ID_USD_FORMATTER.format(vault.live_remaining_usd),
                  })}
                </span>
              )}
            </div>

            {!vault.has_urs && (
              <p className="m-0 text-xs font-medium text-warn">{t("ursRequiredHint")}</p>
            )}
          </div>

          {mayDecide && (
            <Button
              variant="primary"
              size="md"
              type="button"
              disabled={!vault.has_urs || vault.protocol_locked || hasOpenJob || analyzeBusy}
              onClick={handleAnalyze}
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{analyzeBusy ? t("startingAnalysis") : t("runAnalysis")}</span>
            </Button>
          )}
        </div>

        {analyzeProblem !== null && (
          <Alert tone="fail" role="alert" title={t(`problem.${analyzeProblem}`)} />
        )}

        {pollLost && <Alert tone="fail" role="alert" title={t("pollLost")} />}

        {jobs.length > 0 && (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface shadow-xs">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-sunken/70 text-[11px] font-semibold tracking-wide text-ink-muted uppercase">
                  <th scope="col" className="px-4 py-2.5">
                    {t("colJob")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colJobStatus")}
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    {t("colJobResult")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {jobs.map((job) => (
                  <tr key={job.id}>
                    <th scope="row" className="px-4 py-3 text-xs font-semibold text-ink">
                      <div className="flex flex-col gap-0.5">
                        <span>
                          {job.job_kind === "vault_analysis"
                            ? t("jobKindVault")
                            : t("jobKindDraft", { rev: job.rev })}
                        </span>
                        <span className="text-[11px] font-normal text-ink-muted tabular-nums">
                          {t("pagesCount", { count: job.pages })} · {formatWhen(when, job.at)}
                        </span>
                      </div>
                    </th>
                    <td className="px-4 py-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-semibold ${JOB_TONES[job.status]}`}
                        >
                          <JobStatusIcon status={job.status} />
                          <span>{t(`jobStatus.${job.status}`)}</span>
                        </span>
                        {job.status === "running" && (
                          <ElapsedTimer startedAt={job.started_at} fallback={job.at} />
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      {job.status === "queued" &&
                        mayDecide &&
                        (!currentUserName || job.name === currentUserName) && (
                          <Button
                            variant="secondary"
                            size="sm"
                            type="button"
                            disabled={cancellingId === job.id}
                            onClick={() => handleCancelJob(job.id)}
                          >
                            {cancellingId === job.id ? t("cancelling") : t("cancelJob")}
                          </Button>
                        )}
                      {job.status === "succeeded" && job.run_id !== null && (
                        <Link
                          href={`/runs/${encodeURIComponent(job.run_id)}`}
                          className={buttonClasses("primary", "sm", "no-underline")}
                        >
                          <span>{t("openMatrixAndFindings")}</span>
                          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                        </Link>
                      )}
                      {job.status === "failed" && (
                        <Alert
                          tone="fail"
                          role="alert"
                          title={t("jobFailedTitle")}
                        >
                          {job.message === "cancelled by user"
                            ? t("jobCancelled")
                            : job.message
                              ? t("jobFailedDetail")
                              : t("jobFailedFallback")}
                        </Alert>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
