import type { DraftTestStep } from "@/api/client";

export type PrintedValueInput = NonNullable<
  DraftTestStep["traced"][number]["urs_limit"]
>;

export type DraftValuesTranslator = (
  key: string,
  values?: Record<string, string>,
) => string;

const numberFormatter = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 3 });

/** Formats a parsed printed limit or value in Indonesian using `draft.values.*`. */
export function formatPrinted(t: DraftValuesTranslator, v: PrintedValueInput): string {
  switch (v.type) {
    case "range": {
      if (v.min != null && v.max != null) {
        return `${numberFormatter.format(v.min)}–${numberFormatter.format(v.max)} ${v.unit}`;
      }
      if (v.min != null) {
        return t(v.min_exclusive ? "values.above" : "values.atLeast", {
          min: numberFormatter.format(v.min),
          unit: v.unit,
        });
      }
      return t(v.max_exclusive ? "values.below" : "values.atMost", {
        max: numberFormatter.format(v.max ?? 0),
        unit: v.unit,
      });
    }
    case "number":
      return `${numberFormatter.format(v.value)} ${v.unit}`;
    case "tolerance":
      return t("values.tolerance", {
        nominal: numberFormatter.format(v.nominal),
        unit: v.unit,
        tolerance: numberFormatter.format(v.tolerance),
        toleranceUnit: v.tolerance_unit,
      });
    case "text":
      return v.value;
    case "ambiguous":
      return t("values.ambiguous", {
        readings: v.readings.map((r) => numberFormatter.format(r)).join(" / "),
      });
  }
}
