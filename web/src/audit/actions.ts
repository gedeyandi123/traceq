"use server";

import { revalidatePath } from "next/cache";

import { api, type AccessReviewExportView, type IdpRoster } from "@/api/client";
import { isReauthRequiredResponse } from "@/auth/oidc";
import { consumeSignatureBearerHeaders } from "@/auth/session";

export type AccessReviewSignError =
  | "conflict"
  | "forbidden"
  | "unauthorized"
  | "reauth_required"
  | "payloadTooLarge"
  | "unprocessable"
  | "failed";

export type IssueAccessReviewActionState = {
  ok: boolean;
  error?: AccessReviewSignError;
  detail?: string;
  exportRecord?: AccessReviewExportView;
  submittedAt?: number;
};

function field(form: FormData, name: string): string | undefined {
  const v = form.get(name);
  return typeof v === "string" && v.trim() !== "" ? v.trim() : undefined;
}

function errorFromStatus(status: number): AccessReviewSignError | undefined {
  if (status === 409) return "conflict";
  if (status === 403) return "forbidden";
  if (status === 401) return "unauthorized";
  if (status === 413) return "payloadTooLarge";
  if (status === 422) return "unprocessable";
  return status >= 200 && status < 300 ? undefined : "failed";
}

function extractDetail(error: unknown): string | undefined {
  if (error && typeof error === "object" && "detail" in error) {
    const d = (error as { detail?: unknown }).detail;
    if (typeof d === "string" && d.trim() !== "") return d;
  }
  return undefined;
}

/** Signs (`reviewed`) and exports an immutable Periodic User-Access Review PDF (#548).
 * Forwards `httpOnly` fresh-auth bearer headers via `consumeSignatureBearerHeaders()`. */
export async function issueAccessReviewAction(
  _prevState: IssueAccessReviewActionState,
  form: FormData,
): Promise<IssueAccessReviewActionState> {
  const fromAt = field(form, "from_at") ?? "";
  const toAt = field(form, "to_at") ?? "";
  const expectedContentHash = field(form, "expected_content_hash") ?? "";
  const rawNote = form.get("review_note");
  const reviewNote = typeof rawNote === "string" && rawNote.trim() !== "" ? rawNote.trim() : null;
  const rawRoster = form.get("idp_roster_json");

  if (fromAt === "" || toAt === "" || expectedContentHash === "") {
    return { ok: false, error: "unprocessable" };
  }

  let idpRoster: IdpRoster | null = null;
  if (typeof rawRoster === "string" && rawRoster.trim() !== "") {
    try {
      idpRoster = JSON.parse(rawRoster) as IdpRoster;
    } catch (err) {
      return {
        ok: false,
        error: "unprocessable",
        detail: err instanceof Error ? err.message : "Invalid IdP roster JSON",
      };
    }
  }

  let failed: AccessReviewSignError | undefined;
  let detail: string | undefined;
  let exportRecord: AccessReviewExportView | undefined;
  try {
    const { data, error, response } = await api.POST("/audit/access-reviews", {
      headers: await consumeSignatureBearerHeaders(),
      body: {
        from_at: fromAt,
        to_at: toAt,
        expected_content_hash: expectedContentHash,
        review_note: reviewNote,
        idp_roster: idpRoster,
      },
    });
    failed = isReauthRequiredResponse(response)
      ? "reauth_required"
      : errorFromStatus(response.status);
    detail = extractDetail(error);
    exportRecord = data;
  } catch (err) {
    failed = "failed";
    detail = err instanceof Error ? err.message : undefined;
  }

  revalidatePath("/audit/access-review");
  revalidatePath("/audit");

  return failed
    ? { ok: false, error: failed, detail }
    : { ok: true, exportRecord, submittedAt: Date.now() };
}
