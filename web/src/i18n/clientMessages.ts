import type { AbstractIntlMessages } from "next-intl";

/** Namespaces forwarded by the root layout to every page (audit P6 / #432). */
export const ROOT_CLIENT_NAMESPACES = [
  "ui",
  "common",
  "app",
  "runHeader",
  "runs",
  "signin",
] as const;

/** Namespaces forwarded per run sub-route so each page ships only what it uses (A3-M3 / #495). */
export const RUN_ROUTE_CLIENT_NAMESPACES = {
  matrix: ["matrix", "decisions"],
  findings: ["findings", "decisions", "matrix"],
  leftOut: ["leftOut"],
  eval: ["eval"],
  draft: ["draft", "decisions", "matrix", "upload"],
  protocol: ["protocol", "decisions", "draft", "matrix", "signature"],
  execution: ["execution", "decisions", "draft", "matrix", "protocol", "signature"],
  rounds: ["rounds", "decisions", "draft", "protocol", "signature", "upload"],
  report: ["report", "decisions", "execution", "matrix", "protocol", "signature"],
} as const satisfies Record<string, readonly string[]>;

/** Union of all run workspace client namespaces (kept for global message completeness checks). */
export const RUN_CLIENT_NAMESPACES = [
  ...ROOT_CLIENT_NAMESPACES,
  ...new Set(Object.values(RUN_ROUTE_CLIENT_NAMESPACES).flat()),
] as const;

export function pickClientMessages(
  allMessages: AbstractIntlMessages,
  namespaces: readonly string[],
): AbstractIntlMessages {
  const picked: AbstractIntlMessages = {};
  for (const ns of namespaces) {
    if (ns in allMessages) {
      picked[ns] = allMessages[ns]!;
    }
  }
  return picked;
}
