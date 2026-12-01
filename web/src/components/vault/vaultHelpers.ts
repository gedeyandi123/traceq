import type { UploadJobView, VaultView } from "@/api/client";

export const DOC_TYPES = [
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

export type DocType = (typeof DOC_TYPES)[number];

export type QueuedFile = {
  id: string;
  file: File;
  docId: string;
  rev: number;
  status: "pending" | "uploading" | "uploaded" | "error";
  errorKey?: UploadProblem;
};

export type UploadProblem =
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

export const JOB_TONES: Record<UploadJobView["status"], string> = {
  queued: "border-info-edge bg-info-soft text-info",
  running: "border-warn-edge bg-warn-soft text-warn",
  succeeded: "border-pass-edge bg-pass-soft text-pass",
  failed: "border-fail-edge bg-fail-soft text-fail",
};

export function problemOfStatus(status: number): UploadProblem {
  if (status === 409) return "conflict";
  if (status === 413) return "tooLarge";
  if (status === 402) return "budget";
  if (status === 403) return "forbidden";
  if (status === 401) return "unauthorized";
  if (status === 429) return "tooManyRequests";
  if (status === 415 || status === 422) return "invalid";
  return "failed";
}

export function suggestDocId(filename: string): string {
  const stem = filename.replace(/\.[^.]+$/, "");
  const cleaned = stem.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[^A-Za-z0-9]+/, "");
  return (cleaned || "DOC-1").slice(0, 64);
}

export function isDocxFile(file: File): boolean {
  return (
    file.name.toLowerCase().endsWith(".docx") ||
    file.type === "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
  );
}

export function contentTypeForFile(file: File): string | null {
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

export function formatElapsed(
  startedAtIso: string | null,
  fallbackIso: string,
  nowMs: number,
): string {
  const base = Date.parse(startedAtIso ?? fallbackIso);
  if (!Number.isFinite(base)) return "00:00";
  const sec = Math.max(0, Math.floor((nowMs - base) / 1000));
  const mm = String(Math.floor(sec / 60)).padStart(2, "0");
  const ss = String(sec % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

export function vaultChanged(prev: VaultView, next: VaultView): boolean {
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
    if (
      !a ||
      !b ||
      a.doc_id !== b.doc_id ||
      a.latest.rev !== b.latest.rev ||
      a.latest.id !== b.latest.id
    ) {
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

export const ID_USD_FORMATTER = new Intl.NumberFormat("id-ID", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${ID_MB_FORMATTER.format(bytes / (1024 * 1024))} MB`;
}
