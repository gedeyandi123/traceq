import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../messages/id.json";

const { session, get } = vi.hoisted(() => ({
  session: vi.fn<() => Promise<unknown>>(),
  get: vi.fn(),
}));

vi.mock("@/auth/session", () => ({
  currentSession: session,
  bearerHeaders: vi.fn(async () => ({})),
}));
vi.mock("@/api/client", () => ({ api: { GET: get } }));
vi.mock("@/auth/actions", () => ({ signOutAction: vi.fn() }));
vi.mock("next-intl/server", () => ({
  getTranslations: async (ns: string) => (key: string) =>
    (messages as unknown as Record<string, Record<string, string>>)[ns]?.[key] ?? `${ns}.${key}`,
  getMessages: async () => messages,
}));
vi.mock("@/i18n/request", () => ({ LOCALE: "id" }));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
  useSelectedLayoutSegment: () => null,
  usePathname: () => "/runs/run-fallback-1",
}));

import UploadPage from "./(home)/equipment/[equipment]/upload/page";
import RunsPage from "./(home)/runs/page";
import RunWorkspaceLayout from "./(run)/runs/[runId]/layout";

const ACTIVE_SESSION = {
  subject: "demo-0001",
  issuer: "http://127.0.0.1:9000",
  name: "Ayu Kartika Sari",
  username: "ayu",
  roles: [],
  mayDecide: true,
  mayApprove: false,
  mayExecute: true,
  mayWitness: false,
};

describe("signed out, 401, 503, and 404 handling (P0-4, UX-04)", () => {
  beforeEach(() => {
    session.mockResolvedValue(null);
    get.mockReset();
    delete process.env.TRACEQ_OIDC_CLIENT_ID;
  });

  it("a run screen shows a landmarked sign-in shell, not a not-found, and loads nothing", async () => {
    const ui = await RunWorkspaceLayout({
      params: Promise.resolve({ runId: "run-1" }),
      children: <p>run content</p>,
    });
    render(ui);
    expect(screen.getByRole("banner")).toBeTruthy();
    expect(screen.getByRole("main")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1, name: messages.runs.signedOutTitle })).toBeTruthy();
    expect(screen.getByText(messages.runs.signedOutBody)).toBeTruthy();
    expect(screen.queryByText("run content")).toBeNull();
    const homeLink = screen.getByRole("link", { name: messages.app.title });
    expect(homeLink.getAttribute("href")).toBe("/");
    const link = screen.getByRole("link", { name: messages.signin.link });
    expect(link.getAttribute("href")).toBe("/signin?next=%2Fruns%2Frun-1");
    expect(get).not.toHaveBeenCalled();
  });

  it("a run screen renders SignedOutAlert when backend returns 401", async () => {
    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockResolvedValue({ response: { status: 401 }, data: undefined, error: undefined });

    const ui = await RunWorkspaceLayout({
      params: Promise.resolve({ runId: "run-401" }),
      children: <p>run content</p>,
    });
    render(ui);
    expect(screen.getByRole("heading", { level: 1, name: messages.runs.signedOutTitle })).toBeTruthy();
    expect(screen.getByRole("link", { name: messages.signin.link }).getAttribute("href")).toBe(
      "/signin?next=%2Fruns%2Frun-401",
    );
    expect(screen.queryByText("run content")).toBeNull();
  });

  it("a run screen renders retryable unavailable view on 503 instead of notFound()", async () => {
    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockResolvedValue({ response: { status: 503 }, data: undefined, error: undefined });

    const ui = await RunWorkspaceLayout({
      params: Promise.resolve({ runId: "run-503" }),
      children: <p>run content</p>,
    });
    render(ui);
    expect(screen.getByRole("heading", { level: 1, name: messages.runs.unavailableTitle })).toBeTruthy();
    expect(screen.getByText(messages.runs.unavailable)).toBeTruthy();
    expect(screen.getByRole("link", { name: messages.ui.retry }).getAttribute("href")).toBe(
      "/runs/run-503",
    );
    expect(screen.queryByText("run content")).toBeNull();
  });

  it("a run screen calls notFound() strictly on HTTP 404", async () => {
    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockResolvedValue({ response: { status: 404 }, data: undefined, error: undefined });

    await expect(
      RunWorkspaceLayout({
        params: Promise.resolve({ runId: "run-404" }),
        children: <p>run content</p>,
      }),
    ).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("RunWorkspaceLayout uses stage_summary from GET /runs/{run_id} without speculative /protocol, /rounds, or /execution calls (Phase 4.2)", async () => {
    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockImplementation(async (path: string) => {
      if (path === "/runs/{run_id}") {
        return {
          response: { status: 200 },
          data: {
            run_id: "run-stage-1",
            created: "2026-12-01T00:00:00Z",
            equipment: "TP-201",
            model: "claude-haiku-5-5",
            mode: "replay",
            pipeline_version: "1",
            review_package: null,
            stage_summary: {
              protocol_status: "approved",
              execution_status: "in_progress",
              open_deviations: 1,
              submitted_deviations: 0,
              current_round: { round_number: 2, status: "ready_for_protocol" },
            },
          },
          error: undefined,
        };
      }
      return { response: { status: 404 }, data: undefined, error: undefined };
    });

    await RunWorkspaceLayout({
      params: Promise.resolve({ runId: "run-stage-1" }),
      children: <p>run content</p>,
    });

    const calledPaths = get.mock.calls.map((c) => String(c[0]));
    expect(calledPaths).toContain("/runs/{run_id}");
    expect(calledPaths).toContain("/runs");
    expect(calledPaths).not.toContain("/runs/{run_id}/protocol");
    expect(calledPaths).not.toContain("/runs/{run_id}/rounds");
    expect(calledPaths).not.toContain("/runs/{run_id}/execution");
  });

  it("RunWorkspaceLayout degrades gracefully to static run label when non-fatal GET /runs returns 503", async () => {
    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockImplementation(async (path: string) => {
      if (path === "/runs/{run_id}") {
        return {
          response: { status: 200 },
          data: {
            run_id: "run-fallback-1",
            created: "2026-12-01T00:00:00Z",
            equipment: "TP-201",
            model: "claude-haiku-5-5",
            mode: "replay",
            pipeline_version: "1",
            review_package: null,
          },
          error: undefined,
        };
      }
      if (path === "/runs") {
        return { response: { status: 503 }, data: undefined, error: undefined };
      }
      return { response: { status: 404 }, data: undefined, error: undefined };
    });

    const ui = await RunWorkspaceLayout({
      params: Promise.resolve({ runId: "run-fallback-1" }),
      children: <p>run content</p>,
    });
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {ui}
      </NextIntlClientProvider>,
    );

    expect(screen.getByText("run content")).toBeTruthy();
    expect(screen.getByText("run-fallback-1")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Ganti analisis/ })).toBeNull();
  });

  it("the /runs list asks to sign in instead of saying the API is down (signed out & 401)", async () => {
    const { unmount } = render(await RunsPage());
    expect(screen.getByText(messages.runs.signedOutBody)).toBeTruthy();
    expect(screen.getByRole("link", { name: messages.signin.link }).getAttribute("href")).toBe(
      "/signin?next=/runs",
    );
    expect(screen.queryByText(messages.runs.unavailableTitle)).toBeNull();
    expect(get).not.toHaveBeenCalled();
    unmount();

    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockResolvedValue({ response: { status: 401 }, data: undefined, error: undefined });
    render(await RunsPage());
    expect(screen.getByText(messages.runs.signedOutBody)).toBeTruthy();
    expect(screen.queryByText(messages.runs.unavailableTitle)).toBeNull();
  });

  it("the /runs list shows unavailable on 503", async () => {
    session.mockResolvedValue(ACTIVE_SESSION);
    get.mockResolvedValue({ response: { status: 503 }, data: undefined, error: undefined });

    render(await RunsPage());
    expect(screen.getByText(messages.runs.unavailableTitle)).toBeTruthy();
  });

  it("the upload page checks isOidcMode() for its sign-in CTA label", async () => {
    get.mockResolvedValue({ response: { status: 401 }, data: undefined, error: undefined });
    const { unmount } = render(await UploadPage({ params: Promise.resolve({ equipment: "TP-201" }) }));
    const demoLink = screen.getByRole("link", { name: messages.signin.link });
    expect(demoLink.getAttribute("href")).toBe("/signin?next=/equipment/TP-201/upload");
    unmount();

    process.env.TRACEQ_OIDC_CLIENT_ID = "traceq-web";
    try {
      render(await UploadPage({ params: Promise.resolve({ equipment: "TP-201" }) }));
      const oidcLink = screen.getByRole("link", { name: messages.signin.linkOidc });
      expect(oidcLink.getAttribute("href")).toBe("/signin?next=/equipment/TP-201/upload");
    } finally {
      delete process.env.TRACEQ_OIDC_CLIENT_ID;
    }
  });
});
