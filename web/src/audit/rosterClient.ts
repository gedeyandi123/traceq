import type { IdpRoster, IdpRosterUser } from "@/api/client";

export const ROSTER_MAX_BYTES = 512 * 1024;
export const ROSTER_MAX_USERS = 5000;
export const ROSTER_MAX_ROLES_PER_USER = 64;
export const ROSTER_MAX_STRING_LENGTH = 200;

export const ACCESS_REVIEW_REAUTH_STORAGE_KEY = "traceq:reauth:access-review";

const ALLOWED_TOP_KEYS = new Set(["schema_version", "issuer", "exported_at", "users"]);
const ALLOWED_USER_KEYS = new Set(["subject", "display_name", "enabled", "roles"]);
const TZ_SUFFIX_RE = /(?:[zZ]|[+-]\d{2}:\d{2})$/;

export type RosterParseResult =
  | {
      ok: true;
      roster: IdpRoster;
      canonicalJson: string;
      filename: string;
      bytes: number;
    }
  | { ok: false; kind: "tooLarge"; bytes: number }
  | { ok: false; kind: "invalidJson"; reason: string }
  | { ok: false; kind: "invalidSchema"; reason: string };

export type AccessReviewReauthDraft = {
  period_from: string;
  period_to: string;
  review_note: string;
  roster_filename: string | null;
  roster_json: string | null;
  expected_preview_hash: string;
};

export type StorageSaveResult = { ok: true } | { ok: false; reason: string };
export type StorageRestoreResult =
  | { kind: "none" }
  | { kind: "ok"; draft: AccessReviewReauthDraft }
  | { kind: "error"; reason: string };

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function validateNonBlankString(value: unknown, fieldName: string): string | null {
  if (typeof value !== "string") return `${fieldName} must be a string`;
  if (value.trim().length === 0) return `${fieldName} must not be blank`;
  if (value.length > ROSTER_MAX_STRING_LENGTH) {
    return `${fieldName} exceeds ${ROSTER_MAX_STRING_LENGTH} characters`;
  }
  return null;
}

/** Client-side validator mirroring `src/traceq/access_review/roster.py` (`<= 512 KB`, `schema_version = 1`).
 * Rejects extra keys (such as raw realm exports containing `credentials`) before sending to API. */
export function parseAndValidateRosterJson(rawText: string, filename: string): RosterParseResult {
  const bytes = new TextEncoder().encode(rawText).byteLength;
  if (bytes > ROSTER_MAX_BYTES) {
    return { ok: false, kind: "tooLarge", bytes };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch (err) {
    return {
      ok: false,
      kind: "invalidJson",
      reason: err instanceof Error ? err.message : "Invalid JSON",
    };
  }

  if (!isPlainObject(parsed)) {
    return { ok: false, kind: "invalidSchema", reason: "Root must be a JSON object" };
  }

  for (const key of Object.keys(parsed)) {
    if (!ALLOWED_TOP_KEYS.has(key)) {
      return { ok: false, kind: "invalidSchema", reason: `Unexpected key: ${key}` };
    }
  }

  if (parsed.schema_version !== 1) {
    return { ok: false, kind: "invalidSchema", reason: "schema_version must equal 1" };
  }

  const issuerErr = validateNonBlankString(parsed.issuer, "issuer");
  if (issuerErr) {
    return { ok: false, kind: "invalidSchema", reason: issuerErr };
  }
  const issuer = parsed.issuer as string;

  if (typeof parsed.exported_at !== "string" || !TZ_SUFFIX_RE.test(parsed.exported_at)) {
    return {
      ok: false,
      kind: "invalidSchema",
      reason: "exported_at must be an ISO-8601 timestamp with timezone offset",
    };
  }
  if (Number.isNaN(Date.parse(parsed.exported_at))) {
    return { ok: false, kind: "invalidSchema", reason: "exported_at is not a valid timestamp" };
  }
  const exportedAt = parsed.exported_at;

  if (!Array.isArray(parsed.users)) {
    return { ok: false, kind: "invalidSchema", reason: "users must be an array" };
  }
  if (parsed.users.length > ROSTER_MAX_USERS) {
    return {
      ok: false,
      kind: "invalidSchema",
      reason: `users exceeds ${ROSTER_MAX_USERS} entries`,
    };
  }

  const seenSubjects = new Set<string>();
  const validatedUsers: IdpRosterUser[] = [];
  for (let i = 0; i < parsed.users.length; i++) {
    const rawUser = parsed.users[i];
    if (!isPlainObject(rawUser)) {
      return { ok: false, kind: "invalidSchema", reason: `users[${i}] must be an object` };
    }
    for (const key of Object.keys(rawUser)) {
      if (!ALLOWED_USER_KEYS.has(key)) {
        return {
          ok: false,
          kind: "invalidSchema",
          reason: `users[${i}] has unexpected key: ${key}`,
        };
      }
    }

    const subErr = validateNonBlankString(rawUser.subject, `users[${i}].subject`);
    if (subErr) return { ok: false, kind: "invalidSchema", reason: subErr };
    const subject = rawUser.subject as string;
    if (seenSubjects.has(subject)) {
      return { ok: false, kind: "invalidSchema", reason: `Duplicate subject: ${subject}` };
    }
    seenSubjects.add(subject);

    const nameErr = validateNonBlankString(rawUser.display_name, `users[${i}].display_name`);
    if (nameErr) return { ok: false, kind: "invalidSchema", reason: nameErr };
    const displayName = rawUser.display_name as string;

    if (typeof rawUser.enabled !== "boolean") {
      return {
        ok: false,
        kind: "invalidSchema",
        reason: `users[${i}].enabled must be a boolean`,
      };
    }

    if (!Array.isArray(rawUser.roles)) {
      return {
        ok: false,
        kind: "invalidSchema",
        reason: `users[${i}].roles must be an array`,
      };
    }
    if (rawUser.roles.length > ROSTER_MAX_ROLES_PER_USER) {
      return {
        ok: false,
        kind: "invalidSchema",
        reason: `users[${i}].roles exceeds ${ROSTER_MAX_ROLES_PER_USER} entries`,
      };
    }

    const validatedRoles: string[] = [];
    for (let j = 0; j < rawUser.roles.length; j++) {
      const roleErr = validateNonBlankString(rawUser.roles[j], `users[${i}].roles[${j}]`);
      if (roleErr) return { ok: false, kind: "invalidSchema", reason: roleErr };
      validatedRoles.push(rawUser.roles[j] as string);
    }

    validatedUsers.push({
      subject,
      display_name: displayName,
      enabled: rawUser.enabled,
      roles: validatedRoles,
    });
  }

  const roster: IdpRoster = {
    schema_version: 1,
    issuer,
    exported_at: exportedAt,
    users: validatedUsers,
  };
  const canonicalJson = JSON.stringify(roster);
  const canonicalBytes = new TextEncoder().encode(canonicalJson).byteLength;
  if (canonicalBytes > ROSTER_MAX_BYTES) {
    return { ok: false, kind: "tooLarge", bytes: canonicalBytes };
  }

  return {
    ok: true,
    roster,
    canonicalJson,
    filename,
    bytes,
  };
}

export async function parseAndValidateRosterFile(file: File): Promise<RosterParseResult> {
  if (file.size > ROSTER_MAX_BYTES) {
    return { ok: false, kind: "tooLarge", bytes: file.size };
  }
  let text: string;
  try {
    text = await file.text();
  } catch (err) {
    return {
      ok: false,
      kind: "invalidJson",
      reason: err instanceof Error ? err.message : "Failed to read file",
    };
  }
  return parseAndValidateRosterJson(text, file.name);
}

export function saveAccessReviewReauthDraft(
  storage: Pick<Storage, "setItem">,
  draft: AccessReviewReauthDraft,
): StorageSaveResult {
  try {
    storage.setItem(ACCESS_REVIEW_REAUTH_STORAGE_KEY, JSON.stringify(draft));
    return { ok: true };
  } catch (err) {
    return {
      ok: false,
      reason: err instanceof Error ? err.message : "sessionStorage write failed",
    };
  }
}

export function restoreAccessReviewReauthDraft(
  storage: Pick<Storage, "getItem" | "removeItem">,
): StorageRestoreResult {
  let raw: string | null;
  try {
    raw = storage.getItem(ACCESS_REVIEW_REAUTH_STORAGE_KEY);
    if (raw !== null) {
      storage.removeItem(ACCESS_REVIEW_REAUTH_STORAGE_KEY);
    }
  } catch (err) {
    return {
      kind: "error",
      reason: err instanceof Error ? err.message : "sessionStorage read failed",
    };
  }

  if (raw === null || raw.trim() === "") {
    return { kind: "none" };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch (err) {
    return {
      kind: "error",
      reason: err instanceof Error ? err.message : "Stored re-auth draft is corrupt JSON",
    };
  }

  if (!isPlainObject(parsed)) {
    return { kind: "error", reason: "Stored re-auth draft is not an object" };
  }

  if (
    typeof parsed.period_from !== "string" ||
    typeof parsed.period_to !== "string" ||
    typeof parsed.review_note !== "string" ||
    typeof parsed.expected_preview_hash !== "string" ||
    (parsed.roster_filename !== null && typeof parsed.roster_filename !== "string") ||
    (parsed.roster_json !== null && typeof parsed.roster_json !== "string")
  ) {
    return { kind: "error", reason: "Stored re-auth draft has invalid field types" };
  }

  return {
    kind: "ok",
    draft: {
      period_from: parsed.period_from,
      period_to: parsed.period_to,
      review_note: parsed.review_note,
      roster_filename: parsed.roster_filename,
      roster_json: parsed.roster_json,
      expected_preview_hash: parsed.expected_preview_hash,
    },
  };
}
