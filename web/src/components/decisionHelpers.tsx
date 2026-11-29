"use client";

import type { useTranslations } from "next-intl";

import type { Decision } from "@/api/client";
import { formatWhen } from "@/components/formatWhen";
import type { DecideActionState } from "@/decisions/actions";

export type DecisionsT = ReturnType<typeof useTranslations<"decisions">>;
export type MatrixT = ReturnType<typeof useTranslations<"matrix">>;

export function decisionSummary(td: DecisionsT, tm: MatrixT, d: Decision): string {
  const when = formatWhen(td, d.at);
  if (d.decision === "edited") {
    if (d.coverage === null) return td("made.editedStep", { name: d.name, when });
    return td("made.edited", {
      class: tm(`classes.${d.coverage ?? "none"}`),
      name: d.name,
      when,
    });
  }
  return td(`made.${d.decision}`, { name: d.name, when });
}

export function DecisionEntry({ td, tm, d }: { td: DecisionsT; tm: MatrixT; d: Decision }) {
  return (
    <div className="space-y-1">
      <div className="text-xs font-medium text-ink">{decisionSummary(td, tm, d)}</div>
      {d.reason && <div className="text-xs text-ink-muted italic">{d.reason}</div>}
    </div>
  );
}

export function wrapLegacyAction(
  action: (formData: FormData) => void | Promise<void>,
): (prevState: DecideActionState, formData: FormData) => Promise<DecideActionState> {
  return async (_prevState, formData) => {
    await action(formData);
    return { ok: true, submittedAt: Date.now() };
  };
}
