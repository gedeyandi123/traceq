import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { vi } from "vitest";

import messages from "../../../messages/id.json";

vi.mock("next-intl/server", () => ({
  getTranslations: async (namespace: string) => {
    const table = (messages as unknown as Record<string, Record<string, unknown>>)[namespace] ?? {};
    return (key: string) => String(table[key] ?? key);
  },
}));

vi.mock("@/auth/session", () => ({
  currentSession: vi.fn(async () => null),
  bearerHeaders: vi.fn(async () => ({})),
}));

vi.mock("@/api/client", () => ({
  api: { GET: vi.fn() },
}));

import RunsPage from "./page";

test("signed-out home page renders only one sign-in prompt without duplicate banner (A3-M1)", async () => {
  const element = await RunsPage();
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      {element}
    </NextIntlClientProvider>,
  );

  expect(screen.queryByText(messages.runs.signedOutBanner)).toBeNull();
  expect(screen.getByText(messages.runs.signedOutTitle)).toBeDefined();
  expect(screen.getAllByRole("link", { name: messages.signin.link })).toHaveLength(1);
});
