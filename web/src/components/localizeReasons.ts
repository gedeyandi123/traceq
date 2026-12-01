export const HUMAN_AC_PREFIX = "to be set by a human";

const HUMAN_AC_REASON_KEYS: Readonly<Record<string, string>> = {
  "no acceptance criterion in the sources": "no_ac_in_sources",
  "no source cited": "no_source_cited",
  "source not given": "source_not_given",
  "quote not on the page": "quote_not_on_page",
  "value not in the quote": "value_not_in_quote",
};

const DROP_REASON_KEYS: Readonly<Record<string, string>> = {
  "bad answer": "bad_answer",
  "quote check": "quote_check",
  "quote not on page": "quote_not_on_page",
  "quote not on page or value not in it": "quote_or_value_missing",
  "duplicate id": "duplicate_id",
  "uncertain OCR reading": "uncertain_ocr",
  "document not given": "document_not_given",
  "no detail": "no_detail",
  "stage not in quote": "stage_not_in_quote",
  "number not read": "number_not_read",
  "value not read from the print": "value_not_read",
  "unknown id": "unknown_id",
  "unknown area": "unknown_area",
  "not on the page": "not_on_page",
  "id not on the page": "id_not_on_page",
  "unknown context": "unknown_context",
};

export type Translator = (key: string, values?: Record<string, string>) => string;

function extractHumanAcSuffix(raw: string): string | null {
  const lower = raw.toLowerCase();
  if (!lower.startsWith(`${HUMAN_AC_PREFIX}:`)) return null;
  return raw.slice(HUMAN_AC_PREFIX.length + 1).trim();
}

/** Localizes a backend `acceptance_flag` into Indonesian when it matches a known English reason. */
export function localizeAcceptanceFlag(uiT: Translator, flag: string | null | undefined): string {
  if (!flag) return "";
  const trimmed = flag.trim();
  const suffix = extractHumanAcSuffix(trimmed) ?? trimmed;
  const key = HUMAN_AC_REASON_KEYS[suffix];
  return key ? uiT(`humanAcReasons.${key}`) : flag;
}

/** Localizes a backend `DroppedClaim.reason` into Indonesian, preserving unknown values verbatim. */
export function localizeDropReason(
  leftOutT: Translator,
  uiT: Translator,
  reason: string,
): string {
  const trimmed = reason.trim();
  const suffix = extractHumanAcSuffix(trimmed);
  if (suffix !== null) {
    const humanKey = HUMAN_AC_REASON_KEYS[suffix];
    if (humanKey) {
      return leftOutT("humanAcPrefix", { reason: uiT(`humanAcReasons.${humanKey}`) });
    }
    return reason;
  }
  const dropKey = DROP_REASON_KEYS[trimmed];
  return dropKey ? leftOutT(`dropReasons.${dropKey}`) : reason;
}

const NOT_COMPARED_REASON_KEYS: Readonly<Record<string, string>> = {
  "no number": "no_number",
  "the URS states a tolerance around a nominal value": "urs_tolerance",
  "the URS states a single number; the acceptance criterion does not": "urs_single_ac_not",
  "the URS states a two-sided range": "urs_two_sided_range",
  "the acceptance criterion is a tolerance around a nominal value": "ac_tolerance",
};

const UNITS_DO_NOT_COMPARE_RE = /^units do not compare \((.+) and (.+)\)$/;

/** Localizes a backend `not_compared` reason from `compare.py`, preserving unknown strings. */
export function localizeNotComparedReason(uiT: Translator, reason: string): string {
  const trimmed = reason.trim();
  const key = NOT_COMPARED_REASON_KEYS[trimmed];
  if (key) {
    return uiT(`notComparedReasons.${key}`);
  }
  const unitsMatch = UNITS_DO_NOT_COMPARE_RE.exec(trimmed);
  if (unitsMatch) {
    return uiT("notComparedReasons.units_do_not_compare", {
      acUnit: unitsMatch[1] ?? "",
      ursUnit: unitsMatch[2] ?? "",
    });
  }
  return reason;
}
