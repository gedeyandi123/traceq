import { cache } from "react";

import {
  api,
  fetchAuditTrail,
  type AccessReviewListResponse,
  type AuditTrailFetchResult,
  type AuditTrailQuery,
  type DecisionCounts,
  type DemoPresetsView,
  type DraftUploads,
  type EquipmentSummary,
  type ExecutionView,
  type ProtocolView,
  type QualificationReportView,
  type RunRoundsView,
  type RunSummary,
  type VaultView,
} from "@/api/client";
import { bearerHeaders, currentSession } from "@/auth/session";

export type RunFetchResult =
  | { kind: "ok"; data: RunSummary }
  | { kind: "unauthorized" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for a single RunSummary preserving 401 vs 404 vs unavailable (ADR 0014). */
export const fetchRun = cache(async (runId: string): Promise<RunFetchResult> => {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  try {
    const res = await api.GET("/runs/{run_id}", {
      params: { path: { run_id: runId } },
      headers: await bearerHeaders(),
    });
    if (res.data) return { kind: "ok", data: res.data };
    if (res.response.status === 401) return { kind: "unauthorized" };
    if (res.response.status === 404) return { kind: "not_found" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
});

export type RunsListFetchResult =
  | { kind: "ok"; data: RunSummary[] }
  | { kind: "unauthorized" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for the Run history list (`GET /runs`). */
export const fetchRunsList = cache(async (): Promise<RunsListFetchResult> => {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  try {
    const res = await api.GET("/runs", {
      headers: await bearerHeaders(),
    });
    if (res.data) return { kind: "ok", data: res.data };
    if (res.response.status === 401) return { kind: "unauthorized" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
});

export type DecisionCountsFetchResult =
  | { kind: "ok"; data: DecisionCounts }
  | { kind: "unauthorized" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for DecisionCounts preserving 401 vs 404 vs unavailable (ADR 0014). */
export const fetchDecisionCountsResult = cache(
  async (runId: string): Promise<DecisionCountsFetchResult> => {
    const session = await currentSession();
    if (session === null) return { kind: "unauthorized" };
    try {
      const res = await api.GET("/runs/{run_id}/decision-counts", {
        params: { path: { run_id: runId } },
        headers: await bearerHeaders(),
      });
      if (res.data) return { kind: "ok", data: res.data };
      if (res.response.status === 401) return { kind: "unauthorized" };
      if (res.response.status === 404) return { kind: "not_found" };
      return { kind: "unavailable" };
    } catch {
      return { kind: "unavailable" };
    }
  },
);

/** Deduplicated per-request fetch for DecisionCounts (ADR 0014). */
export const fetchDecisionCounts = cache(async (runId: string): Promise<DecisionCounts | null> => {
  const res = await fetchDecisionCountsResult(runId);
  return res.kind === "ok" ? res.data : null;
});

export type ProtocolFetchResult =
  | { kind: "ok"; data: ProtocolView }
  | { kind: "unauthorized" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for the Assembled Protocol (ADR 0014). */
export const fetchProtocol = cache(async (runId: string): Promise<ProtocolFetchResult> => {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  try {
    const res = await api.GET("/runs/{run_id}/protocol", {
      params: { path: { run_id: runId } },
      headers: await bearerHeaders(),
    });
    if (res.data) return { kind: "ok", data: res.data };
    if (res.response.status === 401) return { kind: "unauthorized" };
    if (res.response.status === 404) return { kind: "not_found" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
});

export type ExecutionFetchResult =
  | { kind: "ok"; data: ExecutionView }
  | { kind: "unauthorized" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for Protocol Execution (ADR 0013, ADR 0014). */
export const fetchExecution = cache(async (runId: string): Promise<ExecutionFetchResult> => {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  try {
    const res = await api.GET("/runs/{run_id}/execution", {
      params: { path: { run_id: runId } },
      headers: await bearerHeaders(),
    });
    if (res.data) return { kind: "ok", data: res.data };
    if (res.response.status === 401) return { kind: "unauthorized" };
    if (res.response.status === 404) return { kind: "not_found" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
});

export type RoundsFetchResult =
  | { kind: "ok"; data: RunRoundsView }
  | { kind: "unauthorized" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for Review Rounds & Document Versions (Step 6). */
export const fetchRounds = cache(async (runId: string): Promise<RoundsFetchResult> => {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  try {
    const res = await api.GET("/runs/{run_id}/rounds", {
      params: { path: { run_id: runId } },
      headers: await bearerHeaders(),
    });
    if (res.data) return { kind: "ok", data: res.data };
    if (res.response.status === 401) return { kind: "unauthorized" };
    if (res.response.status === 404) return { kind: "not_found" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
});

export type QualificationReportFetchResult =
  | { kind: "ok"; data: QualificationReportView }
  | { kind: "unauthorized" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for Qualification Report preview & exports (Step 7). */
export const fetchQualificationReport = cache(
  async (runId: string): Promise<QualificationReportFetchResult> => {
    const session = await currentSession();
    if (session === null) return { kind: "unauthorized" };
    try {
      const res = await api.GET("/runs/{run_id}/qualification-report", {
        params: { path: { run_id: runId } },
        headers: await bearerHeaders(),
      });
      if (res.data) return { kind: "ok", data: res.data };
      if (res.response.status === 401) return { kind: "unauthorized" };
      if (res.response.status === 404) return { kind: "not_found" };
      return { kind: "unavailable" };
    } catch {
      return { kind: "unavailable" };
    }
  },
);

export type DraftUploadsFetchResult =
  | { kind: "ok"; data: DraftUploads }
  | { kind: "unauthorized" }
  | { kind: "forbidden" }
  | { kind: "not_enabled" }
  | { kind: "unavailable" };

/** The uploaded drafts of an Equipment and the limits an upload must keep. */
export const fetchDraftUploads = cache(
  async (equipment: string): Promise<DraftUploadsFetchResult> => {
    const session = await currentSession();
    if (session === null) return { kind: "unauthorized" };
    try {
      const res = await api.GET("/equipment/{equipment}/drafts", {
        params: { path: { equipment } },
        headers: await bearerHeaders(),
      });
      if (res.data) return { kind: "ok", data: res.data };
      if (res.response.status === 401) return { kind: "unauthorized" };
      if (res.response.status === 403) return { kind: "forbidden" };
      if (res.response.status === 404) return { kind: "not_enabled" };
      return { kind: "unavailable" };
    } catch {
      return { kind: "unavailable" };
    }
  },
);

export type EquipmentListFetchResult =
  | { kind: "ok"; data: EquipmentSummary[] }
  | { kind: "unauthorized" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for the Equipment Registry (`GET /equipment`, Step 7). */
export const fetchEquipmentList = cache(async (): Promise<EquipmentListFetchResult> => {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  try {
    const res = await api.GET("/equipment", {
      headers: await bearerHeaders(),
    });
    if (res.data) return { kind: "ok", data: res.data };
    if (res.response.status === 401) return { kind: "unauthorized" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
});

/** Server-authenticated fetch for the read-only Audit Trail (`GET /audit`). */
export async function fetchAuditTrailServer(
  query: AuditTrailQuery = {},
): Promise<AuditTrailFetchResult> {
  const session = await currentSession();
  if (session === null) return { kind: "unauthorized" };
  return fetchAuditTrail(query, await bearerHeaders());
}

export type AccessReviewListFetchResult =
  | { kind: "ok"; data: AccessReviewListResponse }
  | { kind: "unauthorized" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for immutable Access Review exports (`GET /audit/access-reviews`). */
export const fetchAccessReviewExports = cache(
  async (beforeId?: number): Promise<AccessReviewListFetchResult> => {
    const session = await currentSession();
    if (session === null) return { kind: "unauthorized" };
    try {
      const res = await api.GET("/audit/access-reviews", {
        params: {
          query: beforeId !== undefined ? { before_id: beforeId } : {},
        },
        headers: await bearerHeaders(),
      });
      if (res.data) return { kind: "ok", data: res.data };
      if (res.response.status === 401) return { kind: "unauthorized" };
      return { kind: "unavailable" };
    } catch {
      return { kind: "unavailable" };
    }
  },
);

export type EquipmentVaultFetchResult =
  | { kind: "ok"; data: VaultView }
  | { kind: "unauthorized" }
  | { kind: "forbidden" }
  | { kind: "not_found" }
  | { kind: "unavailable" };

/** Deduplicated per-request fetch for an Equipment's Reference Vault (`GET /equipment/{equipment}/vault`). */
export const fetchEquipmentVault = cache(
  async (equipment: string): Promise<EquipmentVaultFetchResult> => {
    const session = await currentSession();
    if (session === null) return { kind: "unauthorized" };
    try {
      const res = await api.GET("/equipment/{equipment}/vault", {
        params: { path: { equipment } },
        headers: await bearerHeaders(),
      });
      if (res.data) return { kind: "ok", data: res.data };
      if (res.response.status === 401) return { kind: "unauthorized" };
      if (res.response.status === 403) return { kind: "forbidden" };
      if (res.response.status === 404) return { kind: "not_found" };
      return { kind: "unavailable" };
    } catch {
      return { kind: "unavailable" };
    }
  },
);

/** Deduplicated per-request fetch for demo preset availability (`GET /demo/presets`).
 * Returns null when signed out, disabled (404), or unavailable. */
export const fetchDemoPresets = cache(async (): Promise<DemoPresetsView | null> => {
  const session = await currentSession();
  if (session === null) return null;
  try {
    const res = await api.GET("/demo/presets", {
      headers: await bearerHeaders(),
    });
    if (res.data?.enabled) return res.data;
    return null;
  } catch {
    return null;
  }
});
