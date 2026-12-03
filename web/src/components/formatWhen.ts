// The one timestamp format of every screen: run list, run header, decisions and AI Findings.

const DEFAULT_TIME_ZONE = "Asia/Jakarta";

const ZONE_LABELS: Record<string, string> = {
  "Asia/Jakarta": "WIB",
  "Asia/Makassar": "WITA",
  "Asia/Jayapura": "WIT",
  UTC: "UTC",
};

type Formatters = { date: Intl.DateTimeFormat; time: Intl.DateTimeFormat };
const FORMATTERS = new Map<string, Formatters>();

function formattersFor(timeZone: string): Formatters {
  const cached = FORMATTERS.get(timeZone);
  if (cached) return cached;
  const created: Formatters = {
    date: new Intl.DateTimeFormat("id-ID", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      timeZone,
    }),
    time: new Intl.DateTimeFormat("id-ID", {
      hour: "2-digit",
      minute: "2-digit",
      timeZone,
    }),
  };
  FORMATTERS.set(timeZone, created);
  return created;
}

function shortZoneName(at: Date, timeZone: string): string {
  const parts = new Intl.DateTimeFormat("id-ID", {
    timeZone,
    timeZoneName: "short",
  }).formatToParts(at);
  return parts.find((p) => p.type === "timeZoneName")?.value ?? timeZone;
}

/** The display timezone: the explicit one, else `NEXT_PUBLIC_TRACEQ_TIMEZONE`, else WIB; an
 * invalid name falls back to WIB so a bad setting never breaks a screen. */
function resolveTimeZone(explicit?: string): string {
  const configured = explicit || process.env.NEXT_PUBLIC_TRACEQ_TIMEZONE?.trim();
  if (configured) {
    try {
      formattersFor(configured);
      return configured;
    } catch {
      // fall through to the default
    }
  }
  return DEFAULT_TIME_ZONE;
}

/** The zone's UTC offset in minutes at an instant ("GMT+05:30" -> 330). */
function offsetMinutes(at: Date, timeZone: string): number {
  const name = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "longOffset" })
    .formatToParts(at)
    .find((p) => p.type === "timeZoneName")?.value;
  const match = /^GMT(?:([+-])(\d{2}):(\d{2}))?$/.exec(name ?? "");
  if (!match) return 0;
  if (!match[1]) return 0;
  const minutes = Number(match[2]) * 60 + Number(match[3]);
  return match[1] === "-" ? -minutes : minutes;
}

function formatOffset(minutes: number): string {
  const sign = minutes < 0 ? "-" : "+";
  const abs = Math.abs(minutes);
  const hh = String(Math.floor(abs / 60)).padStart(2, "0");
  const mm = String(abs % 60).padStart(2, "0");
  return `${sign}${hh}:${mm}`;
}

/** The first or last instant of a `YYYY-MM-DD` calendar day in the display timezone, as an
 * ISO-8601 string with that day's offset (so `/audit` date filters agree with the timestamps
 * `formatWhen` shows, whatever `NEXT_PUBLIC_TRACEQ_TIMEZONE` is). */
export function dayBoundary(date: string, edge: "start" | "end"): string {
  const timeZone = resolveTimeZone();
  const [year, month, day] = date.split("-").map(Number);
  const wall = edge === "start" ? "00:00:00" : "23:59:59.999999";
  const [hh, mi, ss] = (edge === "start" ? [0, 0, 0] : [23, 59, 59]) as [number, number, number];
  const wallUtc = Date.UTC(year!, month! - 1, day!, hh, mi, ss);
  // The offset depends on the instant, which depends on the offset: settle it in two steps.
  const first = offsetMinutes(new Date(wallUtc), timeZone);
  const offset = offsetMinutes(new Date(wallUtc - first * 60_000), timeZone);
  return `${date}T${wall}${formatOffset(offset)}`;
}

/** Formats an instant as `YYYY-MM-DD` in the configured display timezone (default WIB). */
export function formatDateInputInDisplayTz(at: Date = new Date()): string {
  if (Number.isNaN(at.getTime())) return new Date().toISOString().slice(0, 10);
  const timeZone = resolveTimeZone();
  const parts = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone,
  }).formatToParts(at);
  const y = parts.find((p) => p.type === "year")?.value;
  const m = parts.find((p) => p.type === "month")?.value;
  const d = parts.find((p) => p.type === "day")?.value;
  return y && m && d ? `${y}-${m}-${d}` : at.toISOString().slice(0, 10);
}

/** Options to override the configured display timezone and its short label (primarily for tests). */
export type FormatWhenOptions = {
  timeZone?: string;
  tzLabel?: string;
};

/** The `decisions.when` message, from `useTranslations` or `getTranslations`. */
type When = (key: "when", values: { date: string; time: string; tz: string }) => string;

/** A timestamp as the screens read it ("16/11/2026 16.30 WIB"); the raw value when it does
 * not parse, so one bad value never breaks a screen. `t` is the `decisions` translator. */
export function formatWhen(t: When, iso: string, options?: FormatWhenOptions): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return iso;

  const explicitTz = options?.timeZone?.trim();
  const timeZone = resolveTimeZone(explicitTz);
  const formatters = formattersFor(timeZone);

  const explicitLabel = options?.tzLabel?.trim();
  const envLabel = process.env.NEXT_PUBLIC_TRACEQ_TZ_LABEL?.trim();
  const tz =
    explicitLabel ||
    (!explicitTz ? envLabel : undefined) ||
    ZONE_LABELS[timeZone] ||
    shortZoneName(at, timeZone);

  return t("when", {
    date: formatters.date.format(at),
    time: formatters.time.format(at),
    tz,
  });
}
