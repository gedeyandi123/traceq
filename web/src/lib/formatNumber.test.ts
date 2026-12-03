import { describe, expect, it } from "vitest";

import type { AttemptVersionView, ExecutionRowView } from "@/api/client";
import { formatAttemptValue } from "@/components/ExecutionRowDrawer";
import { formatValue } from "@/components/RequiredObservedUnit";
import { formatExactNumber, formatMegabytes } from "./formatNumber";

describe("formatMegabytes", () => {
  it("keeps exact integer strings for whole MiB values", () => {
    expect(formatMegabytes(10 * 1024 * 1024)).toBe("10");
    expect(formatMegabytes(25 * 1024 * 1024)).toBe("25");
    expect(formatMegabytes(250 * 1024 * 1024)).toBe("250");
  });

  it("formats fractional and sub-1 MB limits without truncating to 0", () => {
    expect(formatMegabytes(Math.round(1.5 * 1024 * 1024))).toBe("1,5");
    expect(formatMegabytes(512 * 1024)).toBe("0,5");
    expect(formatMegabytes(1000)).toBe("<0,01");
    expect(formatMegabytes(0)).toBe("0");
  });
});

describe("formatExactNumber", () => {
  it("preserves exact significant decimals without 3-digit rounding", () => {
    expect(formatExactNumber(1.0004)).toBe("1,0004");
    expect(formatExactNumber(0.0004)).toBe("0,0004");
    expect(formatExactNumber(0.0000125)).toBe("0,0000125");
  });

  it("drops insignificant trailing zeros and keeps id-ID grouping", () => {
    expect(formatExactNumber(1.0)).toBe("1");
    expect(formatExactNumber(1234.5)).toBe("1.234,5");
  });
});

describe("formatValue & formatAttemptValue exact precision (DATA-01)", () => {
  const matrixT = ((key: string, values?: Record<string, string>) => {
    if (key === "values.atMost") return `≤ ${values?.max ?? ""} ${values?.unit ?? ""}`;
    if (key === "values.atLeast") return `≥ ${values?.min ?? ""} ${values?.unit ?? ""}`;
    return key;
  }) as unknown as Parameters<typeof formatValue>[0];

  const execT = ((key: string) => key) as unknown as Parameters<typeof formatAttemptValue>[0];

  it("renders 1.0004 vs <= 1.000 and 0.0004 with full precision in formatValue", () => {
    expect(formatValue(matrixT, { type: "number", value: 1.0004, unit: "mm" })).toBe("1,0004 mm");
    expect(formatValue(matrixT, { type: "number", value: 0.0004, unit: "bar" })).toBe("0,0004 bar");
    expect(formatValue(matrixT, { type: "range", min: null, max: 1.0004, unit: "mm" })).toBe(
      "≤ 1,0004 mm",
    );
    expect(
      formatValue(matrixT, {
        type: "exclusive_range",
        min: 0.0004,
        min_exclusive: true,
        max: 1.0004,
        max_exclusive: false,
        unit: "mg/L",
      }),
    ).toBe("> 0,0004 ≤ 1,0004 mg/L");
  });

  it("renders 1.0004 and 0.0004 with full precision in formatAttemptValue", () => {
    const row = {
      requirement: "URS-1",
      kind: "test_step",
      test_step: {
        acceptance: { type: "range", min: null, max: 1.0, unit: "mm" },
      },
    } as unknown as ExecutionRowView;

    const failAttempt = {
      outcome_kind: "measured",
      value: { type: "number", value: 1.0004 },
    } as unknown as AttemptVersionView;

    const smallAttempt = {
      outcome_kind: "measured",
      value: { type: "number", value: 0.0004 },
    } as unknown as AttemptVersionView;

    expect(formatAttemptValue(execT, row, failAttempt)).toBe("1,0004 mm");
    expect(formatAttemptValue(execT, row, smallAttempt)).toBe("0,0004 mm");
  });
});
