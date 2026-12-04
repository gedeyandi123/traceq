import { render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { vi } from "vitest";

import type { ProtocolView, RunSummary } from "@/api/client";

import messages from "../../messages/id.json";
import { RunSidebar, type RunSidebarBadges } from "./RunSidebar";
import { TooltipProvider } from "./ui/Tooltip";

vi.mock("next/navigation", () => ({
  useSelectedLayoutSegment: () => null,
  usePathname: () => "/runs/r7",
}));

const run: RunSummary = {
  run_id: "r7",
  created: "2026-11-10T08:05:00Z",
  equipment: "TP-201",
  model: "claude-opus-5-5",
  mode: "replay",
  pipeline_version: "1",
};

function renderSidebar(
  collapsed: boolean,
  badges: RunSidebarBadges = { matrix: 5, findings: 0 },
  protocolStatus: ProtocolView["status"] | null = null,
) {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <TooltipProvider>
        <RunSidebar
          run={run}
          badges={badges}
          protocolStatus={protocolStatus}
          collapsed={collapsed}
          autoCollapsedForDrawer={false}
          onToggleCollapse={() => {}}
          mobileOpen={false}
          onMobileOpenChange={() => {}}
        />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
  return within(screen.getByRole("navigation", { name: "Layar analisis" }));
}

test("collapsed links keep an accessible name: the label, plus the count when there is one", () => {
  const nav = renderSidebar(true);

  // The visible text is gone when collapsed: the name must come from aria-label.
  const matrix = nav.getByRole("link", { name: "Matriks & Triase (5 belum diputuskan)" });
  expect(matrix.getAttribute("href")).toBe("/runs/r7");
  expect(matrix.getAttribute("aria-label")).toBe("Matriks & Triase (5 belum diputuskan)");

  const report = nav.getByRole("link", { name: "Laporan Kualifikasi" });
  expect(report.getAttribute("aria-label")).toBe("Laporan Kualifikasi");
  // Every link of the collapsed nav is named.
  for (const link of nav.getAllByRole("link")) {
    expect((link.getAttribute("aria-label") ?? "").length).toBeGreaterThan(0);
  }
});

test("expanded links are named by their visible text, with no redundant aria-label", () => {
  const nav = renderSidebar(false);
  const report = nav.getByRole("link", { name: /Laporan Kualifikasi/ });
  expect(report.getAttribute("aria-label")).toBeNull();
});

test("expanded sidebar renders compact round/status pills, fail open-deviation tone, canvas rail, and reduced-motion guard", () => {
  const nav = renderSidebar(
    false,
    {
      matrix: 0,
      roundBadge: { roundNumber: 1, status: "returned_for_revision" },
      executionStatus: "in_progress",
      openDeviations: 2,
    },
    "approved",
  );

  const aside = document.querySelector("aside");
  expect(aside?.className).toContain("bg-canvas");
  expect(aside?.className).toContain("w-64");
  expect(aside?.className).toContain("motion-reduce:transition-none");

  const roundPill = nav.getByLabelText("R1 · Dikembalikan");
  expect(roundPill.textContent).toBe("R1");
  expect(roundPill.className).toContain("bg-warn-soft");
  expect(roundPill.className).toContain("text-warn");

  const protocolPill = nav.getByLabelText("Disetujui");
  expect(protocolPill.textContent).toBe("Disetujui");
  expect(protocolPill.className).toContain("bg-pass-soft");

  const execPill = nav.getByLabelText("Sedang berjalan");
  expect(execPill.textContent).toBe("Berjalan");
  expect(execPill.getAttribute("title")).toBe("Sedang berjalan");

  const openDevPill = nav.getByLabelText("2 deviasi terbuka");
  expect(openDevPill.textContent).toBe("2");
  expect(openDevPill.className).toContain("border-fail-edge");
  expect(openDevPill.className).toContain("bg-fail-soft");
  expect(openDevPill.className).toContain("text-fail");
});

test("collapsed sidebar shows fail dot for open deviations and includes statuses in accessible names", () => {
  const nav = renderSidebar(
    true,
    {
      matrix: 3,
      roundBadge: { roundNumber: 2, status: "ready_for_protocol" },
      executionStatus: "in_progress",
      openDeviations: 1,
    },
    "draft",
  );

  const roundsLink = nav.getByRole("link", { name: "Dokumen & Ronde (R2 · Siap protokol)" });
  expect(roundsLink.getAttribute("href")).toBe("/runs/r7/rounds");

  const execLink = nav.getByRole("link", {
    name: "Eksekusi & Deviasi (Sedang berjalan, 1 deviasi terbuka)",
  });
  const failDot = within(execLink).getByLabelText("1 deviasi terbuka");
  expect(failDot.className).toContain("bg-fail");
});

test("mobile drawer exposes TraceQ home link and explicit exit links to / and /runs (UX-02)", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <TooltipProvider>
        <RunSidebar
          run={run}
          badges={{}}
          protocolStatus={null}
          collapsed={false}
          autoCollapsedForDrawer={false}
          onToggleCollapse={() => {}}
          mobileOpen={true}
          onMobileOpenChange={() => {}}
        />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );

  const dialog = screen.getByRole("dialog");
  const brandLink = within(dialog).getByRole("link", { name: messages.app.title });
  expect(brandLink.getAttribute("href")).toBe("/");

  const eqLink = within(dialog).getByRole("link", { name: messages.runHeader.equipmentRegistry });
  expect(eqLink.getAttribute("href")).toBe("/");

  const runsLink = within(dialog).getByRole("link", { name: messages.runHeader.runHistory });
  expect(runsLink.getAttribute("href")).toBe("/runs");
});

test("separates open (fail crimson) vs submitted (info sky) deviation indicators in sidebar (DATA-04)", () => {
  const nav = renderSidebar(false, {
    executionStatus: "in_progress",
    openDeviations: 1,
    submittedDeviations: 2,
  });

  const openPill = nav.getByLabelText("1 deviasi terbuka");
  expect(openPill.className).toContain("bg-fail-soft");
  expect(openPill.className).toContain("text-fail");

  const submittedPill = nav.getByLabelText("2 deviasi diajukan");
  expect(submittedPill.className).toContain("bg-info-soft");
  expect(submittedPill.className).toContain("text-info");
});

test("organizes sidebar into 3 groups with calm optional/unready styling and Tautan Global context-leave cues", () => {
  const nav = renderSidebar(false, { matrix: 2, executionStatus: null }, "draft");

  expect(nav.getByText("Alur Kualifikasi")).toBeDefined();
  expect(nav.getByText("Diagnostik Analisis")).toBeDefined();
  expect(nav.getByText("Tautan Global")).toBeDefined();

  const draftLink = nav.getByRole("link", { name: /Pra-Tinjauan Draf/ });
  expect(draftLink.getAttribute("data-stage-state")).toBe("optional");
  expect(draftLink.className).toContain("font-normal");

  const execLink = nav.getByRole("link", { name: /Eksekusi & Deviasi/ });
  expect(execLink.getAttribute("data-stage-state")).toBe("unready");
  expect(execLink.className).toContain("font-normal");

  const reportLink = nav.getByRole("link", { name: /Laporan Kualifikasi/ });
  expect(reportLink.getAttribute("data-stage-state")).toBe("unready");

  for (const globalName of [/Dokumen Acuan/, /Riwayat Analisis/, /Audit Trail/]) {
    const link = nav.getByRole("link", { name: globalName });
    expect(link.getAttribute("title")).toContain("keluar dari ruang kerja analisis");
    expect(link.querySelector("svg")).not.toBeNull();
  }
});

test("enables tooltips when autoCollapsedForDrawer is true even when collapsed is false (UX-03)", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <TooltipProvider>
        <RunSidebar
          run={run}
          badges={{ matrix: 2 }}
          protocolStatus={null}
          collapsed={false}
          autoCollapsedForDrawer={true}
          onToggleCollapse={() => {}}
          mobileOpen={false}
          onMobileOpenChange={() => {}}
        />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );

  const nav = within(screen.getByRole("navigation", { name: "Layar analisis" }));
  const matrixLink = nav.getByRole("link", { name: /Matriks & Triase/ });
  // Radix TooltipTrigger attaches data-state="closed" when wrapped in <Tooltip>
  expect(matrixLink.getAttribute("data-state")).toBe("closed");
});
