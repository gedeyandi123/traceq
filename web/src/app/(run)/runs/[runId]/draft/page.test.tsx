import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, test, vi } from "vitest";

import messages from "../../../../../../messages/id.json";

vi.mock("next-intl/server", () => ({
  getTranslations: async (namespace: string) => {
    const table = (messages as unknown as Record<string, Record<string, unknown>>)[namespace] ?? {};
    return (key: string) => String(table[key] ?? key);
  },
}));

vi.mock("next/navigation", () => ({
  notFound: vi.fn(),
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/auth/session", () => ({
  bearerHeaders: vi.fn(async () => ({ authorization: "Bearer test" })),
}));

vi.mock("@/api/client", () => ({
  api: { GET: vi.fn(async () => ({ response: { status: 200 }, data: undefined })) },
}));

vi.mock("@/decisions/load", () => ({
  decisionError: () => undefined,
  loadDecisions: vi.fn(async () => ({ access: { mode: "readOnly", why: "noRole" } })),
}));

vi.mock("@/runs/fetchers", () => ({
  fetchRun: vi.fn(async () => ({
    kind: "ok",
    data: {
      run_id: "r7",
      created: "2026-11-10T08:05:00Z",
      equipment: "TP-201",
      model: "claude-opus-5-5",
      mode: "replay",
      pipeline_version: "1",
      review_package: null,
    },
  })),
  fetchDraftUploads: vi.fn(async () => ({ kind: "not_enabled" })),
  fetchDemoPresets: vi.fn(async () => null),
}));

vi.mock("@/i18n/ClientMessagesScope", () => ({
  ClientMessagesScope: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

import { api } from "@/api/client";
import DraftPage from "./page";

describe("/runs/[runId]/draft page heading a11y (UX-06)", () => {
  test("keeps <h1> concise, moves EvidenceLabelPill devOnly outside <h1>, and skips GET /protocol-draft when !run.review_package (DATA-09)", async () => {
    vi.mocked(api.GET).mockClear();
    const element = await DraftPage({
      params: Promise.resolve({ runId: "r7" }),
      searchParams: Promise.resolve({}),
    });
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        {element}
      </NextIntlClientProvider>,
    );

    const h1 = screen.getByRole("heading", { level: 1 });
    expect(h1.textContent?.trim()).toBe(messages.draft.title);
    expect(h1.textContent).not.toContain(messages.draft.devOnly);
    expect(screen.getByText(messages.draft.devOnly)).toBeDefined();
    expect(api.GET).not.toHaveBeenCalled();
  });
});
