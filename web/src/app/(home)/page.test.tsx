import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, test, vi } from "vitest";

import messages from "../../../messages/id.json";

const { currentSessionMock, apiGetMock } = vi.hoisted(() => ({
  currentSessionMock: vi.fn(async () => null as unknown),
  apiGetMock: vi.fn(),
}));

vi.mock("next-intl/server", () => ({
  getTranslations: async (namespace: string) => {
    const table = (messages as unknown as Record<string, Record<string, unknown>>)[namespace] ?? {};
    return (key: string) => String(table[key] ?? key);
  },
  getMessages: async () => messages,
}));

vi.mock("@/auth/session", () => ({
  currentSession: currentSessionMock,
  bearerHeaders: vi.fn(async () => ({})),
}));

vi.mock("@/api/client", () => ({
  api: { GET: apiGetMock },
}));

vi.mock("@/i18n/request", () => ({ LOCALE: "id" }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
}));

import EquipmentDocumentsPage from "./equipment/[equipment]/documents/page";
import HomePage from "./page";
import RunsPage from "./runs/page";

describe("(home) pages", () => {
  beforeEach(() => {
    currentSessionMock.mockReset();
    currentSessionMock.mockResolvedValue(null);
    apiGetMock.mockReset();
  });

  test("signed-out home page (/) renders Equipment Registry sign-in prompt without N+1 API calls", async () => {
    const element = await HomePage();
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {element}
      </NextIntlClientProvider>,
    );

    expect(screen.getByText(messages.equipment.signedOutBanner)).toBeDefined();
    expect(screen.getAllByRole("link", { name: messages.signin.link })).toHaveLength(1);
  });

  test("signed-out /runs page renders only one sign-in prompt without duplicate banner", async () => {
    const element = await RunsPage();
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {element}
      </NextIntlClientProvider>,
    );

    expect(screen.queryByText(messages.runs.signedOutBanner)).toBeNull();
    expect(screen.getByText(messages.runs.signedOutBody)).toBeDefined();
    expect(screen.getAllByRole("link", { name: messages.signin.link })).toHaveLength(1);
  });

  test("signed-in HomePage skips sequential fetchDraftUploads probe", async () => {
    currentSessionMock.mockResolvedValue({
      subject: "demo-0001",
      issuer: "http://127.0.0.1:9000",
      name: "Ayu Kartika Sari",
      mayDecide: true,
      mayApprove: false,
      mayExecute: true,
      mayWitness: false,
    });
    apiGetMock.mockImplementation(async (path: string) => {
      if (path === "/equipment") {
        return {
          response: { status: 200 },
          data: [
            {
              equipment: "TP-201",
              vault_document_count: 0,
              has_urs: false,
              run_count: 1,
              latest_run: null,
              latest_round: null,
              latest_protocol: null,
              latest_execution: null,
              latest_qualification_report: null,
            },
          ],
        };
      }
      return { response: { status: 404 }, data: undefined };
    });

    const element = await HomePage();
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {element}
      </NextIntlClientProvider>,
    );

    const calledPaths = apiGetMock.mock.calls.map((c) => String(c[0]));
    expect(calledPaths).toContain("/equipment");
    expect(calledPaths).not.toContain("/equipment/{equipment}/drafts");
    expect(screen.queryByRole("link", { name: "Unggah draf" })).toBeNull();
  });

  test("signed-in /runs renders DataTable with uniform bordered ModeBadge and visible open hint", async () => {
    currentSessionMock.mockResolvedValue({
      subject: "demo-0001",
      issuer: "http://127.0.0.1:9000",
      name: "Ayu Kartika Sari",
      mayDecide: true,
      mayApprove: false,
      mayExecute: true,
      mayWitness: false,
    });
    apiGetMock.mockResolvedValue({
      response: { status: 200 },
      data: [
        {
          run_id: "r7-tp201",
          created: "2026-11-10T08:05:00Z",
          equipment: "TP-201",
          model: "claude-opus-5-5",
          mode: "replay",
          pipeline_version: "1",
          review_package: null,
        },
      ],
    });

    const element = await RunsPage();
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {element}
      </NextIntlClientProvider>,
    );

    const openHint = screen.getByText(messages.runs.openRow);
    expect(openHint.closest("span")?.className).not.toContain("opacity-0");
    const modePill = screen.getByText(messages.runs.replay);
    expect(modePill.className).toContain("border-accent/30");
    expect(modePill.className).toContain("text-[11px]");
  });

  test("EquipmentDocumentsPage renders Buka Analisis Terbaru CTA when latest_run exists and omits when null", async () => {
    currentSessionMock.mockResolvedValue({
      subject: "demo-0001",
      issuer: "http://127.0.0.1:9000",
      name: "Ayu Kartika Sari",
      mayDecide: true,
      mayApprove: false,
      mayExecute: true,
      mayWitness: false,
    });
    const baseVault = {
      equipment: "TP-201",
      name: "Tablet Press",
      category: null,
      notes: null,
      documents: [],
      has_urs: false,
      active_pages: 0,
      protocol_locked: false,
      replays_at_zero_usd: true,
      estimated_live_usd: 0,
      live_budget_usd: 5,
      live_remaining_usd: 5,
      max_pdf_bytes: 1024,
      max_xlsx_bytes: 1024,
      max_text_pages: 10,
      max_scan_pages: 10,
      max_run_pages: 20,
      ocr_available: true,
      cloud_notice: "",
      jobs: [],
    };
    apiGetMock.mockImplementation(async (path: string) => {
      if (path === "/equipment/{equipment}/vault") {
        return { response: { status: 200 }, data: baseVault };
      }
      if (path === "/equipment") {
        return {
          response: { status: 200 },
          data: [
            {
              equipment: "TP-201",
              vault_document_count: 0,
              has_urs: false,
              run_count: 1,
              latest_run: {
                run_id: "r9-latest",
                created: "2026-11-10T08:05:00Z",
                equipment: "TP-201",
                model: "claude-opus-5-5",
                mode: "replay",
                pipeline_version: "1",
              },
              latest_round: null,
              latest_protocol: null,
              latest_execution: null,
              latest_qualification_report: null,
            },
          ],
        };
      }
      return { response: { status: 404 }, data: undefined };
    });

    const elWithRun = await EquipmentDocumentsPage({
      params: Promise.resolve({ equipment: "TP-201" }),
    });
    const { unmount } = render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {elWithRun}
      </NextIntlClientProvider>,
    );
    expect(
      screen.getByRole("link", { name: messages.vault.openLatestRun }).getAttribute("href"),
    ).toBe("/runs/r9-latest");
    unmount();

    apiGetMock.mockImplementation(async (path: string) => {
      if (path === "/equipment/{equipment}/vault") {
        return { response: { status: 200 }, data: baseVault };
      }
      return { response: { status: 404 }, data: undefined };
    });

    const elWithoutRun = await EquipmentDocumentsPage({
      params: Promise.resolve({ equipment: "TP-201" }),
    });
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {elWithoutRun}
      </NextIntlClientProvider>,
    );
    expect(screen.queryByRole("link", { name: messages.vault.openLatestRun })).toBeNull();
  });
});
