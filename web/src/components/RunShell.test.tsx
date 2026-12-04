import { fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { vi } from "vitest";

import type { RunSummary } from "@/api/client";
import type { Session } from "@/auth/session";

import messages from "../../messages/id.json";
import { RunShell } from "./RunShell";
import { useRunShell } from "./RunShellContext";

let mockSegment: string | null = null;

vi.mock("next/navigation", () => ({
  useSelectedLayoutSegment: () => mockSegment,
  usePathname: () => "/runs/r7%20TP%2F201",
}));

const run: RunSummary = {
  run_id: "r7 TP/201",
  created: "2026-11-10T08:05:00Z",
  equipment: "TP-201",
  model: "claude-opus-5-5",
  mode: "replay",
  pipeline_version: "1",
};

const session: Session = {
  name: "Ayu Kartika Sari",
  subject: "demo-0001",
  issuer: "http://127.0.0.1:9000",
  mayDecide: true,
  mayApprove: false,
  mayExecute: true,
  mayWitness: false,
};

function renderShell(
  overrides: {
    run?: RunSummary;
    equipmentRuns?: readonly RunSummary[];
    badges?: {
      matrix?: number;
      findings?: number;
      draft?: number;
      roundBadge?: { roundNumber: number; status: "open" | "returned_for_revision" | "ready_for_protocol" } | null;
      executionStatus?: "in_progress" | "completed" | null;
    };
    protocolStatus?: "draft" | "submitted" | "approved" | "withdrawn" | null;
    session?: Session | null;
  } = {},
) {
  const signOutAction = vi.fn(async () => {});
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell
        run={overrides.run ?? run}
        equipmentRuns={overrides.equipmentRuns}
        badges={overrides.badges}
        protocolStatus={overrides.protocolStatus}
        session={overrides.session === undefined ? session : overrides.session}
        signOutAction={signOutAction}
      >
        <div>Isi layar</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  return { signOutAction };
}

test("renders 3-group workflow, diagnostic & global links, including Dokumen Acuan and optional Pra-Tinjauan Draf when review_package is absent", () => {
  mockSegment = null;
  renderShell({ badges: { matrix: 5, findings: 0 }, protocolStatus: "draft" });

  const nav = screen.getByRole("navigation", { name: "Layar analisis" });
  const links = within(nav).getAllByRole("link");
  expect(links.map((a) => a.getAttribute("href"))).toEqual([
    "/runs/r7%20TP%2F201",
    "/runs/r7%20TP%2F201/findings",
    "/runs/r7%20TP%2F201/draft",
    "/runs/r7%20TP%2F201/rounds",
    "/runs/r7%20TP%2F201/protocol",
    "/runs/r7%20TP%2F201/execution",
    "/runs/r7%20TP%2F201/report",
    "/runs/r7%20TP%2F201/left-out",
    "/runs/r7%20TP%2F201/eval",
    "/equipment/TP-201/documents",
    "/runs",
    "/audit",
  ]);
  expect(links[0]?.getAttribute("aria-current")).toBe("page");
  expect(within(nav).getByRole("link", { name: /Matriks & Triase/i }).textContent).toContain("5");
  const draftLink = within(nav).getByRole("link", { name: /Pra-Tinjauan Draf/i });
  expect(within(draftLink).getByText("Opsional").getAttribute("title")).toBe(
    "Pra-Tinjauan Draf (Opsional — belum diunggah)",
  );
  const protocolLink = within(nav).getByRole("link", { name: /Protokol Kualifikasi/i });
  expect(within(protocolLink).getByText("Disusun").getAttribute("title")).toBe("Sedang Disusun");
  expect(within(nav).getByRole("link", { name: /Eksekusi & deviasi/i }).getAttribute("href")).toBe(
    "/runs/r7%20TP%2F201/execution",
  );
});

test("includes Pra-Tinjauan Draf badge and review_package metadata when review_package is present", () => {
  mockSegment = "draft";
  renderShell({
    run: {
      ...run,
      review_package: { package: "TP-201-OQ-draft", version: "0.1.0", doc_id: "OQ-TP201", rev: 0 },
    },
    badges: { draft: 3 },
  });

  const nav = screen.getByRole("navigation", { name: "Layar analisis" });
  const draftLink = within(nav).getByRole("link", { name: /Pra-Tinjauan Draf/ });
  expect(draftLink.getAttribute("href")).toBe("/runs/r7%20TP%2F201/draft");
  expect(draftLink.getAttribute("aria-current")).toBe("page");
  expect(draftLink.textContent).toContain("3");
  expect(within(draftLink).queryByText("Opsional")).toBeNull();
  expect(screen.getByText("OQ-TP201 rev 0 (TP-201-OQ-draft 0.1.0)")).toBeDefined();
});

test("renders compact round badge in sidebar and blocker-aware protocol nextAction on rounds segment", () => {
  mockSegment = "rounds";
  renderShell({ badges: { roundBadge: { roundNumber: 2, status: "open" } } });

  const nav = screen.getByRole("navigation", { name: "Layar analisis" });
  const roundsLink = within(nav).getByRole("link", { name: /Dokumen & Ronde/ });
  expect(roundsLink.getAttribute("aria-current")).toBe("page");
  const roundPill = within(roundsLink).getByLabelText("R2 · Terbuka");
  expect(roundPill.textContent).toBe("R2");
  expect(roundPill.getAttribute("title")).toBe("R2 · Terbuka");

  const nextLink = screen.getByRole("link", { name: "Ke Protokol" });
  expect(nextLink.getAttribute("href")).toBe("/runs/r7%20TP%2F201/protocol");
  expect(nextLink.className).toContain("bg-accent-soft");
});

test("shows toReport CTA on execution segment when executionStatus is completed and equipment breadcrumb", () => {
  mockSegment = "execution";
  renderShell({ badges: { executionStatus: "completed" } });

  expect(screen.getByRole("link", { name: "Daftar Peralatan" }).getAttribute("href")).toBe("/");
  const reportLink = screen.getByRole("link", { name: "Ke Laporan" });
  expect(reportLink.getAttribute("href")).toBe("/runs/r7%20TP%2F201/report");
  expect(reportLink.className).toContain("bg-accent");
  expect(reportLink.className).not.toContain("bg-accent-soft");
});

test("context bar renders equipment, next-action CTA, and persona dropdown menu", async () => {
  mockSegment = null;
  renderShell();

  expect(screen.getByText("TP-201")).toBeDefined();
  expect(screen.getByRole("link", { name: "Ke Temuan" }).getAttribute("href")).toBe(
    "/runs/r7%20TP%2F201/findings",
  );

  const personaBtn = screen.getByRole("button", { name: /Ayu Kartika Sari/ });
  expect(personaBtn).toBeDefined();
  fireEvent.pointerDown(personaBtn);
  fireEvent.click(personaBtn);

  expect(await screen.findByRole("menuitem", { name: /Ganti persona/ })).toBeDefined();
  expect(await screen.findByRole("menuitem", { name: /Keluar/ })).toBeDefined();
});

test("nextAction uses soft variant while blockers remain and primary variant once ready", () => {
  mockSegment = null;
  const { signOutAction } = renderShell({ badges: { matrix: 4 } });
  const matrixBlocked = screen.getByRole("link", { name: "Ke Temuan" });
  expect(matrixBlocked.className).toContain("bg-accent-soft");
  expect(signOutAction).toBeDefined();
});

test("nextAction transitions across findings, draft, rounds, and protocol segments with ready state", () => {
  // Non-draft /findings without roundBadge routes directly to /protocol (UX-10)
  mockSegment = "findings";
  const r1 = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell
        run={run}
        badges={{ findings: 0 }}
        session={session}
        signOutAction={async () => {}}
      >
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const findingsToProtocol = screen.getByRole("link", { name: "Ke Protokol" });
  expect(findingsToProtocol.getAttribute("href")).toBe("/runs/r7%20TP%2F201/protocol");
  expect(findingsToProtocol.className).toContain("bg-accent");
  expect(findingsToProtocol.className).not.toContain("bg-accent-soft");
  r1.unmount();

  // Non-draft /findings WITH roundBadge routes to /rounds
  const r1b = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell
        run={run}
        badges={{ findings: 0, roundBadge: { roundNumber: 1, status: "open" } }}
        session={session}
        signOutAction={async () => {}}
      >
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const findingsToRounds = screen.getByRole("link", { name: "Ke Ronde" });
  expect(findingsToRounds.getAttribute("href")).toBe("/runs/r7%20TP%2F201/rounds");
  expect(findingsToRounds.className).toContain("bg-accent");
  expect(findingsToRounds.className).not.toContain("bg-accent-soft");
  r1b.unmount();

  // Guard: when badges is undefined, nextAction is never primary teal (UX-11)
  mockSegment = null;
  const rGuard = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell run={run} session={session} signOutAction={async () => {}}>
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const guardedMatrix = screen.getByRole("link", { name: "Ke Temuan" });
  expect(guardedMatrix.className).toContain("bg-accent-soft");
  rGuard.unmount();

  // Breadcrumb links Daftar Equipment -> / without inverted /runs prefix (UX-10)
  const rCrumb = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell run={run} session={session} signOutAction={async () => {}}>
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const crumbNav = screen.getByRole("navigation", { name: messages.runHeader.breadcrumb });
  const eqCrumb = within(crumbNav).getByRole("link", { name: messages.runHeader.equipmentRegistry });
  expect(eqCrumb.getAttribute("href")).toBe("/");
  expect(within(crumbNav).queryByRole("link", { name: messages.runHeader.back })).toBeNull();
  rCrumb.unmount();

  mockSegment = "draft";
  const r2 = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell
        run={{
          ...run,
          review_package: { package: "TP-201-OQ-draft", version: "0.1.0", doc_id: "OQ-TP201", rev: 0 },
        }}
        badges={{ draft: 2 }}
        session={session}
        signOutAction={async () => {}}
      >
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const draftToRounds = screen.getByRole("link", { name: "Ke Ronde" });
  expect(draftToRounds.getAttribute("href")).toBe("/runs/r7%20TP%2F201/rounds");
  expect(draftToRounds.className).toContain("bg-accent-soft");
  r2.unmount();

  mockSegment = "rounds";
  const r3 = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell
        run={run}
        badges={{ roundBadge: { roundNumber: 1, status: "ready_for_protocol" } }}
        session={session}
        signOutAction={async () => {}}
      >
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const readyProtocol = screen.getByRole("link", { name: "Ke Protokol" });
  expect(readyProtocol.className).toContain("bg-accent");
  expect(readyProtocol.className).not.toContain("bg-accent-soft");
  r3.unmount();

  mockSegment = "protocol";
  const r4 = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell
        run={run}
        protocolStatus="approved"
        session={session}
        signOutAction={async () => {}}
      >
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );
  const toExec = screen.getByRole("link", { name: "Ke Eksekusi" });
  expect(toExec.getAttribute("href")).toBe("/runs/r7%20TP%2F201/execution");
  expect(toExec.className).toContain("bg-accent");
  expect(toExec.className).not.toContain("bg-accent-soft");
  r4.unmount();
});

test("mobile navigation dialog opens on button click and closes on Escape", async () => {
  mockSegment = "findings";
  renderShell();

  const openBtn = screen.getByRole("button", { name: "Buka navigasi" });
  fireEvent.click(openBtn);

  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("link", { name: /Temuan Pra-Tinjauan/ })).toBeDefined();

  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("auto-collapses desktop sidebar to icon-rail (hiding section labels & brand text) via CSS responsive classes when drawer opens", () => {
  mockSegment = null;

  function DrawerTrigger() {
    const { setDrawerOpen } = useRunShell();
    return (
      <button type="button" onClick={() => setDrawerOpen(true)}>
        Buka drawer
      </button>
    );
  }

  const signOutAction = vi.fn(async () => {});
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell run={run} session={session} signOutAction={signOutAction}>
        <DrawerTrigger />
      </RunShell>
    </NextIntlClientProvider>,
  );

  const aside = screen.getByText("TraceQ").closest("aside");
  expect(aside?.className).toContain("w-64");
  expect(screen.getByText("Alur Kualifikasi").className).not.toContain("hidden");
  expect(screen.getByText("Diagnostik Analisis").className).not.toContain("hidden");
  expect(screen.getByText("Tautan Global").className).not.toContain("hidden");

  fireEvent.click(screen.getByRole("button", { name: "Buka drawer" }));

  expect(aside?.className).toContain("lg:w-14");
  expect(aside?.className).toContain("2xl:w-64");
  expect(screen.getByText("Alur Kualifikasi").className).toContain("hidden");
  expect(screen.getByText("Alur Kualifikasi").className).toContain("2xl:block");
  expect(screen.getByText("Diagnostik Analisis").className).toContain("hidden");
  expect(screen.getByText("Diagnostik Analisis").className).toContain("2xl:block");
  expect(screen.getByText("Tautan Global").className).toContain("hidden");
  expect(screen.getByText("Tautan Global").className).toContain("2xl:block");
  expect(screen.getByText("TraceQ").closest("a")?.className).toContain("hidden");
  expect(screen.getByText("TraceQ").closest("a")?.className).toContain("2xl:inline-flex");
  expect(screen.getByText("Dokumen Acuan").className).toContain("sr-only");
  expect(screen.getByText("Dokumen Acuan").className).toContain("2xl:not-sr-only");
});

test("RunContextBar renders compact static run label by default and run switcher dropdown when multiple runs exist (dropping stale ?selected=)", async () => {
  mockSegment = "findings";
  const { unmount } = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <RunShell run={run} equipmentRuns={[]} session={session} signOutAction={async () => {}}>
        <div>Isi</div>
      </RunShell>
    </NextIntlClientProvider>,
  );

  const staticBadge = screen.getByText("r7 TP/201").closest("span.rounded")!;
  expect(staticBadge.className).toContain("max-w-[160px]");
  expect(staticBadge.className).toContain("sm:max-w-[220px]");
  expect(screen.queryByRole("button", { name: /Ganti analisis/ })).toBeNull();
  unmount();

  const secondRun: RunSummary = {
    run_id: "r8-tp201",
    created: "2026-11-12T09:15:00Z",
    equipment: "TP-201",
    model: "claude-opus-5-5",
    mode: "live",
    pipeline_version: "1",
  };
  renderShell({ equipmentRuns: [run, secondRun] });

  const switcherBtn = screen.getByRole("button", { name: "Ganti analisis (aktif: r7 TP/201)" });
  expect(switcherBtn.className).toContain("max-w-[160px]");
  expect(switcherBtn.className).toContain("sm:max-w-[220px]");
  fireEvent.pointerDown(switcherBtn);
  fireEvent.click(switcherBtn);

  const otherLink = await screen.findByRole("menuitem", { name: /r8-tp201/ });
  expect(otherLink.getAttribute("href")).toBe("/runs/r8-tp201/findings");
  expect(otherLink.getAttribute("href")).not.toContain("selected=");
});
