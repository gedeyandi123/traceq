import { render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, expect, test, vi } from "vitest";

import messages from "../../../messages/id.json";
import { PdfCitationModal } from "./PdfCitationModal";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("mobile viewport shows fallback card with non-empty PDF file type label", async () => {
  Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 390 });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(null, {
        status: 200,
        headers: { "content-type": "application/pdf" },
      }),
    ),
  );

  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <PdfCitationModal
        open
        onOpenChange={() => undefined}
        runId="r-1"
        cite={{ doc: "URS-TP201", rev: 0, page: 1, quote: "Kecepatan turret" }}
      />
    </NextIntlClientProvider>,
  );

  await waitFor(() => {
    expect(screen.getByText(messages.ui.mobilePdfNotice)).toBeTruthy();
  });
  expect(screen.getByText("PDF (.pdf)")).toBeTruthy();
});
