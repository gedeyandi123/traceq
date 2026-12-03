const exactNumberFormatter = new Intl.NumberFormat("id-ID", {
  maximumFractionDigits: 20,
});

const mbLimitFormatter = new Intl.NumberFormat("id-ID", {
  maximumFractionDigits: 2,
});

/** Format a number with id-ID locale separators while preserving all significant decimal digits
 * (no 3-decimal rounding) so UI display matches backend exact Decimal evaluation (ADR 0013). */
export function formatExactNumber(value: number): string {
  return exactNumberFormatter.format(value);
}

/** Format a byte cap in MiB, keeping exact integer strings ("10", "25") for whole MiB values
 * and showing fractional/sub-1 MB values without "0" truncation. */
export function formatMegabytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0";
  const mib = 1024 * 1024;
  if (bytes % mib === 0) return String(bytes / mib);
  const mb = bytes / mib;
  if (mb < 0.01) return "<0,01";
  return mbLimitFormatter.format(mb);
}
