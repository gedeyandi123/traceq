import { render, screen } from "@testing-library/react";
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
