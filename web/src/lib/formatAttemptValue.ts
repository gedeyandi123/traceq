import type { useTranslations } from "next-intl";

import type { ExecutionView } from "@/api/client";
import { formatExactNumber } from "@/lib/formatNumber";

type ExecT = ReturnType<typeof useTranslations<"execution">>;

type AttemptValueLike =
  | NonNullable<ExecutionView["rows"][number]["attempts"][number]["latest"]>
  | NonNullable<ExecutionView["frozen_copy"]>["rows"][number]["attempts"][number]["versions"][number];

type RowAcceptanceLike = {
  test_step?: {
    acceptance?:
      | { type: string; unit?: string }
      | null;
  } | null;
};

/** Formats a recorded attempt value (or not-performable reason) with its exact unit from acceptance criteria. */
export function formatAttemptValue(
  t: ExecT,
  row: RowAcceptanceLike,
  latest: AttemptValueLike | null | undefined,
): string {
  if (!latest) return "—";
  if (latest.outcome_kind === "not_performable") {
    return t("notPerformableDisplay", { reason: latest.not_performable_reason ?? "" });
  }
  const v = latest.value;
  if (!v) return "—";
  if (v.type === "number") {
    const ac = row.test_step?.acceptance;
    const unit =
      ac &&
      "unit" in ac &&
      typeof ac.unit === "string" &&
      (ac.type === "number" ||
        ac.type === "range" ||
        ac.type === "exclusive_range" ||
        ac.type === "tolerance")
        ? ` ${ac.unit}`
        : "";
    return `${formatExactNumber(v.value)}${unit}`;
  }
  if (v.type === "one_of") {
    return v.not_one_of ? `${t("oneOfNotListed")}: ${v.value}` : v.value;
  }
  return v.value ? t("presentTrue") : t("presentFalse");
}
