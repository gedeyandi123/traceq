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

/** Namespaces forwarded by `(run)/runs/[runId]/layout.tsx` to run workspace pages (audit P5 / #432). */
export const RUN_CLIENT_NAMESPACES = [
  ...ROOT_CLIENT_NAMESPACES,
  "matrix",
  "decisions",
  "findings",
  "leftOut",
  "eval",
  "draft",
  "protocol",
  "execution",
  "rounds",
  "report",
  "signature",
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
