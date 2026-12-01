"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

import { Button } from "./ui";

/** Shared Prev / Next navigation header for slide-over inspection drawers (`MatrixDrawer`,
 * `DraftStepDrawer`, `ProtocolRowDrawer`). */
export function DrawerNavHeader({
  index,
  total,
  prevLabel,
  nextLabel,
  positionLabel,
  onPrev,
  onNext,
}: {
  index: number;
  total: number;
  prevLabel: string;
  nextLabel: string;
  positionLabel?: string;
  onPrev: () => void;
  onNext: () => void;
}) {
  return (
    <div className="flex items-center gap-1">
      <Button
        type="button"
        variant="secondary"
        size="sm"
        onClick={onPrev}
        disabled={index <= 0}
        aria-label={prevLabel}
        className="gap-1 px-2"
      >
        <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="hidden sm:inline">{prevLabel}</span>
      </Button>
      <span className="px-1.5 text-xs font-medium text-ink-muted tabular-nums">
        {index < 0 ? `— / ${total}` : (positionLabel ?? `${index + 1} / ${total}`)}
      </span>
      <Button
        type="button"
        variant="secondary"
        size="sm"
        onClick={onNext}
        disabled={index < 0 || index >= total - 1}
        aria-label={nextLabel}
        className="gap-1 px-2"
      >
        <span className="hidden sm:inline">{nextLabel}</span>
        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
      </Button>
    </div>
  );
}
