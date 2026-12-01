import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { expect, test, vi } from "vitest";

import type { Session } from "@/auth/session";

import messages from "../../messages/id.json";
import { SessionMenu } from "./SessionMenu";

let mockPathname = "/runs/r1/protocol";

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
}));

const switchPersonaAction = vi.fn(async (_next: string) => {});
vi.mock("@/auth/actions", () => ({
  switchPersonaAction: (next: string) => switchPersonaAction(next),
}));

const session = {
  name: "Dewi",
  subject: "u-1",
  issuer: "http://kc/realms/traceq",
  username: "dewi",
  roles: [],
} as unknown as Session;

test("Ganti persona calls the server action with the current path", async () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SessionMenu session={session} signOutAction={async () => {}} />
    </NextIntlClientProvider>,
  );
  const trigger = screen.getByRole("button", { name: /Dewi/ });
  fireEvent.pointerDown(trigger);
  fireEvent.click(trigger);
  fireEvent.click(await screen.findByRole("menuitem", { name: /Ganti persona/ }));
  expect(switchPersonaAction).toHaveBeenCalledWith("/runs/r1/protocol");
});

test("SessionMenu shows Demo badge and demo sign-in link when oidcMode is false", () => {
  const { rerender } = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SessionMenu session={null} signOutAction={async () => {}} oidcMode={false} />
    </NextIntlClientProvider>,
  );
  expect(screen.getByRole("link", { name: "Masuk (identitas demo)" })).toBeTruthy();

  rerender(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SessionMenu session={session} signOutAction={async () => {}} oidcMode={false} />
    </NextIntlClientProvider>,
  );
  expect(screen.getByText("Demo")).toBeTruthy();
});

test("SessionMenu hides Demo badge and shows neutral sign-in link when oidcMode is true", () => {
  const { rerender } = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SessionMenu session={null} signOutAction={async () => {}} oidcMode />
    </NextIntlClientProvider>,
  );
  expect(screen.getByRole("link", { name: "Masuk" })).toBeTruthy();

  rerender(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SessionMenu session={session} signOutAction={async () => {}} oidcMode />
    </NextIntlClientProvider>,
  );
  expect(screen.queryByText("Demo")).toBeNull();
  const trigger = screen.getByRole("button", { name: /Dewi/ });
  fireEvent.pointerDown(trigger);
  fireEvent.click(trigger);
  expect(screen.getByRole("menuitem", { name: /Ganti akun/ })).toBeTruthy();
});

test("SessionMenu hides redundant sign-in button when already on /signin", () => {
  mockPathname = "/signin";
  try {
    const { container } = render(
      <NextIntlClientProvider locale="id" messages={messages}>
        <SessionMenu session={null} signOutAction={async () => {}} oidcMode={false} />
      </NextIntlClientProvider>,
    );
    expect(screen.queryByRole("link", { name: "Masuk (identitas demo)" })).toBeNull();
    expect(container.innerHTML).toBe("");
  } finally {
    mockPathname = "/runs/r1/protocol";
  }
});

test("SessionMenu trigger exposes explicit aria-label for mobile WCAG 4.1.2 (UX-01)", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SessionMenu session={session} signOutAction={async () => {}} />
    </NextIntlClientProvider>,
  );
  const trigger = screen.getByRole("button", { name: /Menu sesi Dewi/ });
  expect(trigger.getAttribute("aria-label")).toBe("Menu sesi Dewi (Hanya membaca)");
});
