import type { components } from "@/api/schema";
import { formatPrinted, type DraftValuesTranslator, type PrintedValueInput } from "./formatPrinted";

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
export function localizeDropReason(uiT: Translator, reason: string): string {
  const trimmed = reason.trim();
  const suffix = extractHumanAcSuffix(trimmed);
  if (suffix !== null) {
    const humanKey = HUMAN_AC_REASON_KEYS[suffix];
    if (humanKey) {
      return uiT("humanAcPrefix", { reason: uiT(`humanAcReasons.${humanKey}`) });
    }
    return reason;
  }
  const dropKey = DROP_REASON_KEYS[trimmed];
  return dropKey ? uiT(`dropReasons.${dropKey}`) : reason;
}

const NOT_COMPARED_REASON_KEYS: Readonly<Record<string, string>> = {
  "no number": "no_number",
  "the URS states a tolerance around a nominal value": "urs_tolerance",
  "the URS states a single number; the acceptance criterion does not": "urs_single_ac_not",
  "the URS states a two-sided range": "urs_two_sided_range",
  "the acceptance criterion is a tolerance around a nominal value": "ac_tolerance",
  "not in the traceability table": "not_in_trace_table",
  "number reads two ways": "number_reads_two_ways",
  "not read as a limit": "not_read_as_limit",
  "requirement not read from the URS": "req_not_read_from_urs",
};

const UNITS_DO_NOT_COMPARE_RE = /^units do not compare \((.+) and (.+)\)$/;
const STEP_NAMES_OTHER_RE =
  /^the Test Step names (.+); the traceability table lists it under (.+)$/;
const AC_PREFIX_RE = /^acceptance criterion: (.+)$/;
const URS_LIMIT_PREFIX_RE = /^URS limit: (.+)$/;

function localizeSingleNotComparedReason(uiT: Translator, reason: string): string | null {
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
  const stepNamesMatch = STEP_NAMES_OTHER_RE.exec(trimmed);
  if (stepNamesMatch) {
    return uiT("notComparedReasons.step_names_other", {
      other: stepNamesMatch[1] ?? "",
      listed: stepNamesMatch[2] ?? "",
    });
  }
  const acPrefixMatch = AC_PREFIX_RE.exec(trimmed);
  if (acPrefixMatch) {
    const sub = acPrefixMatch[1] ?? "";
    const subKey = NOT_COMPARED_REASON_KEYS[sub.trim()];
    return uiT("notComparedReasons.ac_prefix", {
      reason: subKey ? uiT(`notComparedReasons.${subKey}`) : sub,
    });
  }
  const ursPrefixMatch = URS_LIMIT_PREFIX_RE.exec(trimmed);
  if (ursPrefixMatch) {
    const sub = ursPrefixMatch[1] ?? "";
    const subKey = NOT_COMPARED_REASON_KEYS[sub.trim()];
    return uiT("notComparedReasons.urs_prefix", {
      reason: subKey ? uiT(`notComparedReasons.${subKey}`) : sub,
    });
  }
  return null;
}

/** Localizes backend `not_compared` and `not_parsed` reasons from `compare.py` and `draft.py`, preserving unknown strings verbatim. */
export function localizeNotComparedReason(uiT: Translator, reason: string): string {
  const single = localizeSingleNotComparedReason(uiT, reason);
  if (single !== null) {
    return single;
  }
  if (reason.includes("; ")) {
    const parts = reason.split("; ");
    const localizedParts = parts.map((part) => localizeSingleNotComparedReason(uiT, part));
    if (localizedParts.some((p) => p !== null)) {
      return parts.map((part, idx) => localizedParts[idx] ?? part).join("; ");
    }
  }
  return reason;
}

const STEP_FAILURE_KEYS: Readonly<Record<string, string>> = {
  "URS value not verified": "urs_value_not_verified",
  "value awaits confirmation": "value_awaits_confirmation",
  "result does not meet the URS": "result_does_not_meet_urs",
  "condition 1: no Vendor Assessment": "cond1_no_vendor_assessment",
  "condition 1: no assessed area named": "cond1_no_assessed_area",
  "condition 2: date ambiguous, ask for confirmation": "cond2_date_ambiguous",
  "condition 2: protocol not approved by site before execution (CPOB 12.14)":
    "cond2_protocol_not_approved",
  "condition 3: full URS range not tested": "cond3_full_range_not_tested",
};

const SCOPE_NOT_IN_ASSESSMENT_RE =
  /^condition 1: scope ['"](.+)['"] not in vendor assessment$/;
const TRANSPORT_NOT_RETESTED =
  "condition 4: transport-sensitive and not retested at SAT (CPOB 12.24)";
const CONFLICT_DOES_NOT_MEET_RE = /^(.+) does not meet the URS$/;
const PROVED_BY_RE = /^proved by (.+)$/;
const STEP_PREFIX_FAILURE_RE = /^([^:]+): (.+)$/;

/** Localizes a `coverage.py` `StepVerdict.failure` string into Indonesian, preserving unknown values verbatim. */
export function localizeStepFailure(
  uiT: Translator,
  failure: string | null | undefined,
): string {
  if (!failure) return "";
  const trimmed = failure.trim();
  const key = STEP_FAILURE_KEYS[trimmed];
  if (key) {
    return uiT(`coverageReasons.${key}`);
  }
  const scopeMatch = SCOPE_NOT_IN_ASSESSMENT_RE.exec(trimmed);
  if (scopeMatch) {
    return uiT("coverageReasons.cond1_scope_not_in_assessment", {
      scope: scopeMatch[1] ?? "",
    });
  }
  return failure;
}

function localizeCoverageSegment(uiT: Translator, segment: string): string | null {
  const trimmed = segment.trim();
  if (trimmed === TRANSPORT_NOT_RETESTED) {
    return uiT("coverageReasons.cond4_transport_not_retested");
  }
  const stepMatch = STEP_PREFIX_FAILURE_RE.exec(trimmed);
  if (stepMatch) {
    const step = stepMatch[1] ?? "";
    const rawFailure = stepMatch[2] ?? "";
    const localized = localizeStepFailure(uiT, rawFailure);
    if (localized !== rawFailure) {
      return `${step}: ${localized}`;
    }
  }
  return null;
}

/** Localizes a `coverage.py` `Coverage.reason` string into Indonesian, preserving unknown values verbatim. */
export function localizeCoverageReason(
  uiT: Translator,
  reason: string | null | undefined,
): string {
  if (!reason) return "";
  const trimmed = reason.trim();
  if (trimmed === "cannot be tested by the vendor") {
    return uiT("coverageReasons.site_only");
  }
  if (trimmed === "no FAT/SAT step addresses it") {
    return uiT("coverageReasons.gap_no_step");
  }
  const conflictMatch = CONFLICT_DOES_NOT_MEET_RE.exec(trimmed);
  if (conflictMatch) {
    return uiT("coverageReasons.conflict_does_not_meet_urs", {
      doc: conflictMatch[1] ?? "",
    });
  }
  const provedMatch = PROVED_BY_RE.exec(trimmed);
  if (provedMatch) {
    return uiT("coverageReasons.covered_proved_by", {
      docs: provedMatch[1] ?? "",
    });
  }
  if (trimmed === TRANSPORT_NOT_RETESTED) {
    return uiT("coverageReasons.cond4_transport_not_retested");
  }
  const singleSeg = localizeCoverageSegment(uiT, trimmed);
  if (singleSeg !== null) {
    return singleSeg;
  }
  if (trimmed.includes("; ")) {
    const parts = trimmed.split("; ");
    const localizedParts = parts.map((p) => localizeCoverageSegment(uiT, p));
    if (localizedParts.some((p) => p !== null)) {
      return parts.map((p, idx) => localizedParts[idx] ?? p).join("; ");
    }
  }
  return reason;
}

const EN_MONTH_TO_ID: Readonly<Record<string, string>> = {
  Jan: "Jan",
  Feb: "Feb",
  Mar: "Mar",
  Apr: "Apr",
  May: "Mei",
  Jun: "Jun",
  Jul: "Jul",
  Aug: "Agu",
  Sep: "Sep",
  Oct: "Okt",
  Nov: "Nov",
  Dec: "Des",
};

function localizeRuleDate(dateStr: string): string {
  return dateStr.replace(
    /^(\d{2}) ([A-Za-z]{3}) (\d{4})$/,
    (_full, d: string, m: string, y: string) => `${d} ${EN_MONTH_TO_ID[m] ?? m} ${y}`,
  );
}

const VENDOR_NOT_APPROVED_DATED_RE =
  /^(.+) was executed on (\d{2} [A-Za-z]{3} \d{4}), before the site approved it on (\d{2} [A-Za-z]{3} \d{4}); its results cannot be used as Vendor Evidence\.$/;
const VENDOR_NOT_APPROVED_NONE_RE =
  /^(.+) was executed with no site approval of the protocol; its results cannot be used as Vendor Evidence\.$/;
const MISSING_SIGNATURE_RE =
  /^(.+): '(.+)' has no ((?:name|signature|date)(?:, (?:name|signature|date))*)\.$/;
const IMPOSSIBLE_DATE_ORDER_RE =
  /^(.+): '(.+)' is dated (\d{2} [A-Za-z]{3} \d{4}), before '(.+)' on (\d{2} [A-Za-z]{3} \d{4})\.$/;
const SEGREGATION_OF_DUTIES_RE =
  /^(.+): (.+) both (prepared and approved|checked and approved|performed and witnessed) it\.$/;
const OUT_OF_LIMIT_PASS_RE =
  /^(.+) records (.+) against an Acceptance Criterion of (.+) and is marked Pass; it is a failed result to raise as a Deviation\.$/;
const FAILED_NO_DEVIATION_RE =
  /^(.+) is recorded as failed \((.+)\) and no Deviation is raised\.$/;
const EXPIRED_CALIBRATION_RE =
  /^(.+): (.+) was used on (\d{2} [A-Za-z]{3} \d{4}); its calibration was valid until (\d{2} [A-Za-z]{3} \d{4}), so its results lack valid measurement Evidence\.$/;
const CALCULATION_ERROR_RE =
  /^(.+) ([^:\s]+): the (mean|sum|difference|min|max|range) of the recorded values is ([^\s]+), not the ([^\s]+) stated\.$/;

const DUTIES_KEYS: Readonly<Record<string, string>> = {
  "prepared and approved": "prepared_and_approved",
  "checked and approved": "checked_and_approved",
  "performed and witnessed": "performed_and_witnessed",
};

/**
 * Localizes a deterministic `rules.py` `CheckFinding.detail` dispatched strictly by `type`.
 * NEVER call this on `ai_findings` (which are free-form LLM prose). Unknown templates fall back verbatim.
 */
export function localizeCheckFindingDetail(
  uiT: Translator,
  type: components["schemas"]["CheckFinding"]["type"] | string,
  detail: string,
): string {
  const trimmed = detail.trim();
  switch (type) {
    case "vendor_protocol_not_approved": {
      const dated = VENDOR_NOT_APPROVED_DATED_RE.exec(trimmed);
      if (dated) {
        return uiT("checkFindingDetails.vendor_protocol_executed_before_approval", {
          doc: dated[1] ?? "",
          executedDate: localizeRuleDate(dated[2] ?? ""),
          approvedDate: localizeRuleDate(dated[3] ?? ""),
        });
      }
      const noApproval = VENDOR_NOT_APPROVED_NONE_RE.exec(trimmed);
      if (noApproval) {
        return uiT("checkFindingDetails.vendor_protocol_no_site_approval", {
          doc: noApproval[1] ?? "",
        });
      }
      return detail;
    }
    case "missing_signature": {
      const m = MISSING_SIGNATURE_RE.exec(trimmed);
      if (!m) return detail;
      const lacks = (m[3] ?? "")
        .split(", ")
        .map((part) => uiT(`checkFindingDetails.lacks.${part}`))
        .join(", ");
      return uiT("checkFindingDetails.missing_signature", {
        doc: m[1] ?? "",
        role: m[2] ?? "",
        lacks,
      });
    }
    case "impossible_date_order": {
      const m = IMPOSSIBLE_DATE_ORDER_RE.exec(trimmed);
      if (!m) return detail;
      return uiT("checkFindingDetails.impossible_date_order", {
        doc: m[1] ?? "",
        laterRole: m[2] ?? "",
        laterDate: localizeRuleDate(m[3] ?? ""),
        earlierRole: m[4] ?? "",
        earlierDate: localizeRuleDate(m[5] ?? ""),
      });
    }
    case "segregation_of_duties": {
      const m = SEGREGATION_OF_DUTIES_RE.exec(trimmed);
      if (!m) return detail;
      const dutiesKey = DUTIES_KEYS[m[3] ?? ""];
      if (!dutiesKey) return detail;
      return uiT("checkFindingDetails.segregation_of_duties", {
        doc: m[1] ?? "",
        name: m[2] ?? "",
        duties: uiT(`checkFindingDetails.duties.${dutiesKey}`),
      });
    }
    case "out_of_limit_marked_pass": {
      const m = OUT_OF_LIMIT_PASS_RE.exec(trimmed);
      if (!m) return detail;
      return uiT("checkFindingDetails.out_of_limit_marked_pass", {
        step: m[1] ?? "",
        observed: m[2] ?? "",
        acceptance: m[3] ?? "",
      });
    }
    case "failed_result_no_deviation": {
      const m = FAILED_NO_DEVIATION_RE.exec(trimmed);
      if (!m) return detail;
      return uiT("checkFindingDetails.failed_result_no_deviation", {
        step: m[1] ?? "",
        observed: m[2] ?? "",
      });
    }
    case "expired_calibration": {
      const m = EXPIRED_CALIBRATION_RE.exec(trimmed);
      if (!m) return detail;
      return uiT("checkFindingDetails.expired_calibration", {
        doc: m[1] ?? "",
        instrument: m[2] ?? "",
        usedDate: localizeRuleDate(m[3] ?? ""),
        validUntil: localizeRuleDate(m[4] ?? ""),
      });
    }
    case "calculation_error": {
      const m = CALCULATION_ERROR_RE.exec(trimmed);
      if (!m) return detail;
      return uiT("checkFindingDetails.calculation_error", {
        doc: m[1] ?? "",
        step: m[2] ?? "",
        operation: uiT(`checkFindingDetails.ops.${m[3] ?? ""}`),
        expected: m[4] ?? "",
        stated: m[5] ?? "",
      });
    }
    default:
      return detail;
  }
}

export type DraftFindingInput = {
  type: components["schemas"]["DraftCheckFinding"]["type"];
  detail: string;
  requirement: string;
  test_step?: string | null;
  row?: string | null;
  ac?: PrintedValueInput | null;
  urs_limit?: PrintedValueInput | null;
  capability?: PrintedValueInput | null;
};

const REQ_NOT_TESTED_RE =
  /^The traceability table lists (.+) under (.+), but the draft has no such Test Step: the requirement is not tested\.$/;
const CAPABILITY_MAXIMUM_RE =
  /^.+ requires .+, above the maximum .+ the Datasheet (.+) states: the limit may not be reachable\.$/;
const CAPABILITY_SPAN_RE =
  /^.+ requires .+, outside the span .+ the Datasheet (.+) states: the limit may not be reachable\.$/;
const CAPABILITY_ACCURACY_RE =
  /^.+ requires .+, tighter than the .+ accuracy the Datasheet (.+) states: the limit may not be reachable\.$/;
const UNIT_ERROR_PREFIX_RE =
  /: the number is the URS number and the unit is off by a factor of ([^\s.]+)\.$/;
const UNIT_ERROR_DIMENSION_RE =
  /: the number is the URS number and the unit has other dimensions\.$/;
const OUTDATED_REFERENCE_RE =
  /^(.+) cites (.+) Rev\. (.+) in its (description|method|instrument|acceptance criterion), but the register holds (.+) at Rev\. (\d+): the citation may be superseded\.$/;

/**
 * Composes an Indonesian localization of a `draft_rules.py` `DraftCheckFinding` from its
 * structured fields and `formatPrinted`, falling back verbatim to `finding.detail` when
 * required structured fields are absent or the template does not match. NEVER use on `FrozenCopy`.
 */
export function localizeDraftFindingDetail(
  uiT: Translator,
  draftT: DraftValuesTranslator,
  finding: DraftFindingInput,
): string {
  const trimmed = finding.detail.trim();
  switch (finding.type) {
    case "ac_deviates_from_urs": {
      if (!finding.test_step || !finding.requirement || !finding.ac || !finding.urs_limit) {
        return finding.detail;
      }
      return uiT("draftFindingDetails.ac_deviates_from_urs", {
        step: finding.test_step,
        ac: formatPrinted(draftT, finding.ac),
        requirement: finding.requirement,
        urs: formatPrinted(draftT, finding.urs_limit),
      });
    }
    case "requirement_not_tested": {
      const m = REQ_NOT_TESTED_RE.exec(trimmed);
      if (!m) return finding.detail;
      return uiT("draftFindingDetails.requirement_not_tested", {
        requirement: finding.row ?? finding.requirement ?? m[1] ?? "",
        steps: m[2] ?? "",
      });
    }
    case "ac_outside_documented_capability": {
      if (!finding.test_step || !finding.ac || !finding.capability) {
        return finding.detail;
      }
      let variant: "maximum" | "span" | "accuracy" | null = null;
      let doc = "";
      const maxMatch = CAPABILITY_MAXIMUM_RE.exec(trimmed);
      if (maxMatch) {
        variant = "maximum";
        doc = maxMatch[1] ?? "";
      } else {
        const spanMatch = CAPABILITY_SPAN_RE.exec(trimmed);
        if (spanMatch) {
          variant = "span";
          doc = spanMatch[1] ?? "";
        } else {
          const accMatch = CAPABILITY_ACCURACY_RE.exec(trimmed);
          if (accMatch) {
            variant = "accuracy";
            doc = accMatch[1] ?? "";
          }
        }
      }
      if (!variant || !doc) return finding.detail;
      return uiT(`draftFindingDetails.ac_outside_capability_${variant}`, {
        step: finding.test_step,
        ac: formatPrinted(draftT, finding.ac),
        capability: formatPrinted(draftT, finding.capability),
        doc,
      });
    }
    case "unit_error": {
      if (!finding.test_step || !finding.requirement || !finding.ac || !finding.urs_limit) {
        return finding.detail;
      }
      const prefixMatch = UNIT_ERROR_PREFIX_RE.exec(trimmed);
      if (prefixMatch) {
        return uiT("draftFindingDetails.unit_error_prefix", {
          step: finding.test_step,
          ac: formatPrinted(draftT, finding.ac),
          requirement: finding.requirement,
          urs: formatPrinted(draftT, finding.urs_limit),
          factor: prefixMatch[1] ?? "",
        });
      }
      if (UNIT_ERROR_DIMENSION_RE.test(trimmed)) {
        return uiT("draftFindingDetails.unit_error_dimension", {
          step: finding.test_step,
          ac: formatPrinted(draftT, finding.ac),
          requirement: finding.requirement,
          urs: formatPrinted(draftT, finding.urs_limit),
        });
      }
      return finding.detail;
    }
    case "outdated_reference": {
      const m = OUTDATED_REFERENCE_RE.exec(trimmed);
      if (!m) return finding.detail;
      const whereKey = m[4] ?? "";
      return uiT("draftFindingDetails.outdated_reference", {
        step: finding.test_step ?? m[1] ?? "",
        doc: m[2] ?? "",
        citedRev: m[3] ?? "",
        where: uiT(`draftFindingDetails.fields.${whereKey}`),
        currentRev: m[6] ?? "",
      });
    }
    default:
      return finding.detail;
  }
}

const KNOWN_DOC_TYPES = new Set<string>([
  "urs",
  "risk_assessment",
  "datasheet",
  "functional_spec",
  "material_certificate",
  "calibration_certificate",
  "dq_report",
  "fat",
  "sat",
  "iq_protocol",
  "oq_protocol",
  "pq_protocol",
  "vmp",
  "sop",
  "vendor_assessment",
  "protocol_draft",
  "other",
]);

/** Localizes a backend document type slug via `ui.docTypes`, preserving unknown values verbatim. */
export function localizeDocType(uiT: Translator, docType: string): string {
  const normalized = docType.trim().toLowerCase();
  if (KNOWN_DOC_TYPES.has(normalized)) {
    return uiT(`docTypes.${normalized}`);
  }
  return docType;
}

const KNOWN_FINDING_TYPES = new Set<string>([
  "missing_signature",
  "impossible_date_order",
  "segregation_of_duties",
  "out_of_limit_marked_pass",
  "failed_result_no_deviation",
  "vendor_protocol_not_approved",
  "expired_calibration",
  "calculation_error",
  "inconsistent_data",
  "gdp_correction",
  "ac_deviates_from_urs",
  "requirement_not_tested",
  "ac_outside_documented_capability",
  "unit_error",
  "outdated_reference",
]);

/** Localizes a backend finding type key via `ui.findingTypes`, preserving unknown values verbatim. */
export function localizeFindingType(uiT: Translator, findingType: string): string {
  const normalized = findingType.trim();
  if (KNOWN_FINDING_TYPES.has(normalized)) {
    return uiT(`findingTypes.${normalized}`);
  }
  return findingType;
}

const KNOWN_ROLE_SLUGS = new Set<string>([
  "qualification-decider",
  "qualification-approver",
  "qualification-executor",
  "qualification-witness",
  "read_only",
]);

/** Localizes a Keycloak / JWT role slug via `ui.roles`, preserving unknown slugs verbatim. */
export function localizeRoleSlug(uiT: Translator, slug: string): string {
  const normalized = slug.trim();
  if (KNOWN_ROLE_SLUGS.has(normalized)) {
    return uiT(`roles.${normalized}`);
  }
  return slug;
}

const AI_FINDING_SUBJECT_RE = /^([a-z_]+)\s+(\d+)$/;

/** Localizes a `DroppedClaim.id` subject when `claim === "ai_finding"` (e.g., `"outdated_reference 1"`), preserving other subjects verbatim. */
export function localizeDroppedSubject(
  uiT: Translator,
  claim: string,
  subject: string,
): string {
  if (claim !== "ai_finding") return subject;
  const trimmed = subject.trim();
  if (trimmed === "ai_review") {
    return uiT("droppedSubjects.ai_review");
  }
  const m = AI_FINDING_SUBJECT_RE.exec(trimmed);
  if (m) {
    const type = m[1] ?? "";
    const num = m[2] ?? "";
    if (KNOWN_FINDING_TYPES.has(type)) {
      return `${localizeFindingType(uiT, type)} #${num}`;
    }
    return subject;
  }
  if (KNOWN_FINDING_TYPES.has(trimmed)) {
    return localizeFindingType(uiT, trimmed);
  }
  return subject;
}
