export const KNOWN_AUDIT_ACTIONS = [
  "decision recorded",
  "run imported",
  "equipment registered",
  "equipment updated",
  "vault document uploaded",
  "review round opened",
  "review round closed",
  "pre-review report exported",
  "draft uploaded",
  "draft upload succeeded",
  "draft upload failed",
  "draft upload interrupted",
  "draft upload cancelled",
  "vault analysis queued",
  "vault analysis succeeded",
  "vault analysis failed",
  "vault analysis interrupted",
  "vault analysis cancelled",
  "draft step mapped",
  "finding reason recorded",
  "step attributes set",
  "missed number disposition recorded",
  "test step written",
  "test step removed",
  "protocol started",
  "protocol submitted",
  "protocol approved",
  "protocol returned",
  "protocol withdrawn",
  "execution started",
  "execution completed",
  "attempt recorded",
  "attempt corrected",
  "attempt retested",
  "witness confirmed",
  "deviation opened",
  "deviation investigation recorded",
  "deviation submitted",
  "deviation closed",
  "deviation returned",
  "qualification report approved",
  "access review signed",
] as const;

export const KNOWN_RECORD_TYPES = [
  "proposal",
  "run",
  "equipment",
  "vault_document",
  "review_round",
  "upload_job",
  "protocol",
  "protocol_step_attribute",
  "protocol_draft_mapping",
  "protocol_finding_reason",
  "missed_number",
  "written_test_step",
  "execution",
  "execution_attempt",
  "execution_attempt_version",
  "execution_deviation",
  "report_export",
  "access_review",
] as const;

const KNOWN_ACTION_SET = new Set<string>(KNOWN_AUDIT_ACTIONS);
const KNOWN_RECORD_TYPE_SET = new Set<string>(KNOWN_RECORD_TYPES);

const KNOWN_CHANGE_KEYS = new Set<string>([
  "status",
  "decision",
  "coverage",
  "class",
  "stage",
  "witness_required",
  "equipment",
  "rev",
  "pages",
  "job_kind",
  "run_id",
  "name",
  "category",
  "reason",
  "outcome",
  "technical_conclusion",
  "revision_number",
  "doc_id",
  "doc_type",
  "cost_usd",
  "reserved_usd",
  "proposals",
  "requirement",
  "step",
  "kind",
]);

const KNOWN_CHANGE_VALUES = new Set<string>([
  "draft",
  "submitted",
  "approved",
  "withdrawn",
  "in_progress",
  "completed",
  "open",
  "closed",
  "queued",
  "running",
  "succeeded",
  "failed",
  "accepted",
  "edited",
  "rejected",
  "returned_for_revision",
  "ready_for_protocol",
  "vault_analysis",
  "draft_upload",
  "qualified",
  "qualified_with_deviations",
  "not_qualified",
  "true",
  "false",
]);

/** Keys de-prioritized in the compact PERUBAHAN column when richer domain fields exist. */
const LOW_PRIORITY_KEYS = new Set<string>(["sha256", "entry_hash", "prev_hash", "content_hash"]);

export type AuditTranslator = ((key: string, values?: Record<string, string>) => string) & {
  has?: (key: string) => boolean;
};

/** Localizes a backend audit `action` into Indonesian, preserving unknown values verbatim. */
export function localizeAuditAction(t: AuditTranslator, action: string): string {
  if (KNOWN_ACTION_SET.has(action)) {
    return t(`actions.${action}`);
  }
  return action;
}

/** Localizes a backend audit `record_type` into Indonesian, preserving unknown values verbatim. */
export function localizeAuditRecordType(t: AuditTranslator, recordType: string): string {
  if (KNOWN_RECORD_TYPE_SET.has(recordType)) {
    return t(`recordTypes.${recordType}`);
  }
  return recordType;
}

function localizeChangeKey(t: AuditTranslator, key: string): string {
  if (KNOWN_CHANGE_KEYS.has(key)) {
    return t(`changeKeys.${key}`);
  }
  return key;
}

function formatScalar(t: AuditTranslator, value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") {
    return t(`changeValues.${String(value)}`);
  }
  if (typeof value === "string") {
    if (KNOWN_CHANGE_VALUES.has(value)) {
      return t(`changeValues.${value}`);
    }
    return value;
  }
  if (typeof value === "number") return String(value);
  if (Array.isArray(value)) return `[${value.length}]`;
  return JSON.stringify(value);
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function orderedEntries(obj: Record<string, unknown>): Array<[string, unknown]> {
  const entries = Object.entries(obj).filter(([, val]) => val !== null && val !== undefined);
  const primary = entries.filter(([k]) => !LOW_PRIORITY_KEYS.has(k));
  const secondary = entries.filter(([k]) => LOW_PRIORITY_KEYS.has(k));
  return [...primary, ...secondary];
}

function formatHumanObject(
  t: AuditTranslator,
  obj: Record<string, unknown>,
  maxLen = 56,
): string {
  const parts: string[] = [];
  for (const [key, val] of orderedEntries(obj)) {
    parts.push(`${localizeChangeKey(t, key)}: ${formatScalar(t, val)}`);
    if (parts.length >= 2) break;
  }
  const summary = parts.length > 0 ? parts.join(", ") : JSON.stringify(obj);
  return summary.length <= maxLen ? summary : `${summary.slice(0, maxLen - 1)}…`;
}

/** Produces a concise Indonesian summary of `old_value` / `new_value` for the PERUBAHAN column. */
export function summarizeAuditChange(
  t: AuditTranslator,
  oldValue: unknown,
  newValue: unknown,
  fallback: string,
): string {
  const hasOld = oldValue !== null && oldValue !== undefined;
  const hasNew = newValue !== null && newValue !== undefined;
  if (!hasOld && !hasNew) return fallback;

  if (isPlainObject(oldValue) && isPlainObject(newValue)) {
    const diffs: string[] = [];
    const allKeys = [...new Set([...Object.keys(oldValue), ...Object.keys(newValue)])];
    const sortedKeys = [
      ...allKeys.filter((k) => !LOW_PRIORITY_KEYS.has(k)),
      ...allKeys.filter((k) => LOW_PRIORITY_KEYS.has(k)),
    ];
    for (const k of sortedKeys) {
      const ov = oldValue[k];
      const nv = newValue[k];
      if (JSON.stringify(ov) !== JSON.stringify(nv)) {
        diffs.push(
          `${localizeChangeKey(t, k)}: ${formatScalar(t, ov)} → ${formatScalar(t, nv)}`,
        );
        if (diffs.length >= 2) break;
      }
    }
    if (diffs.length > 0) {
      const joined = diffs.join("; ");
      return joined.length <= 64 ? joined : `${joined.slice(0, 63)}…`;
    }
  }

  if (!hasOld) {
    return isPlainObject(newValue)
      ? formatHumanObject(t, newValue)
      : `→ ${formatScalar(t, newValue)}`;
  }
  if (!hasNew) {
    return isPlainObject(oldValue)
      ? `${formatHumanObject(t, oldValue)} → —`
      : `${formatScalar(t, oldValue)} → —`;
  }
  const left = isPlainObject(oldValue)
    ? formatHumanObject(t, oldValue, 28)
    : formatScalar(t, oldValue);
  const right = isPlainObject(newValue)
    ? formatHumanObject(t, newValue, 28)
    : formatScalar(t, newValue);
  return `${left} → ${right}`;
}
