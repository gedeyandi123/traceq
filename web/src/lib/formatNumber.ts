const exactNumberFormatter = new Intl.NumberFormat("id-ID", {
  maximumFractionDigits: 20,
});

/** Format a number with id-ID locale separators while preserving all significant decimal digits
 * (no 3-decimal rounding) so UI display matches backend exact Decimal evaluation (ADR 0013). */
export function formatExactNumber(value: number): string {
  return exactNumberFormatter.format(value);
}
