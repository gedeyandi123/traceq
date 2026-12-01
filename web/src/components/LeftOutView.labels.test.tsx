import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it } from "vitest";

import type { DroppedClaim } from "@/api/client";
import messages from "../../messages/id.json";
import { LeftOutView } from "./LeftOutView";
import { localizeAcceptanceFlag } from "./localizeReasons";

const dropped: DroppedClaim[] = [
  { claim: "ai_finding", id: "AI-001", reason: "quote not on page" },
  { claim: "required_document", id: "VMP-001", reason: "stage not in quote" },
  { claim: "draft_step", id: "OQ-01 p2 S-1", reason: "uncertain OCR reading" },
  { claim: "signature", id: "FAT-001 p3 QA", reason: "custom raw fallback" },
  {
    claim: "acceptance",
    id: "URS-TP201-007",
    reason: "to be set by a human: no source cited",
  },
];

describe("LeftOutView & reason localization", () => {
  it("localizes backend claim kinds and known drop reasons into Indonesian", () => {
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        <LeftOutView dropped={dropped} completeness={null} />
      </NextIntlClientProvider>,
    );

    expect(screen.getByText("Jenis: Temuan AI")).toBeDefined();
    expect(screen.queryByText("Jenis: ai_finding")).toBeNull();
    expect(screen.getByText("Jenis: Dokumen wajib")).toBeDefined();
    expect(screen.getByText("Jenis: Langkah draf protokol")).toBeDefined();
    expect(screen.getByText("Jenis: Tanda tangan")).toBeDefined();

    expect(screen.getByText("Kutipan tidak ditemukan di halaman")).toBeDefined();
    expect(screen.queryByText("quote not on page")).toBeNull();
    expect(screen.getByText("Tahap tidak tercantum dalam kutipan")).toBeDefined();
    expect(screen.getByText("Pembacaan OCR tidak pasti")).toBeDefined();
    expect(screen.getByText("custom raw fallback")).toBeDefined();

    expect(
      screen.getByText("Harus ditetapkan oleh manusia: tidak ada sumber yang dikutip"),
    ).toBeDefined();
    expect(screen.queryByText("to be set by a human: no source cited")).toBeNull();
  });

  it("localizes English acceptance_flag reasons while preserving Indonesian or empty values", () => {
    const uiMessages = messages.ui as Record<string, unknown>;
    const humanAcReasons = (uiMessages.humanAcReasons ?? {}) as Record<string, string>;
    const uiT = (key: string) => {
      const sub = key.startsWith("humanAcReasons.")
        ? key.slice("humanAcReasons.".length)
        : key;
      return humanAcReasons[sub] ?? key;
    };

    expect(
      localizeAcceptanceFlag(uiT, "to be set by a human: no acceptance criterion in the sources"),
    ).toBe("tidak ada kriteria penerimaan di dokumen sumber");
    expect(localizeAcceptanceFlag(uiT, "to be set by a human: value not in the quote")).toBe(
      "nilai tidak tercantum dalam kutipan",
    );
    expect(localizeAcceptanceFlag(uiT, "tidak ada kriteria penerimaan di sumber")).toBe(
      "tidak ada kriteria penerimaan di sumber",
    );
    expect(localizeAcceptanceFlag(uiT, null)).toBe("");
    expect(localizeAcceptanceFlag(uiT, "")).toBe("");
  });
});
