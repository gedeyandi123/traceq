// The sign-in screen over the persona list (spec #105).
import { render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";

import messages from "../../messages/id.json";
import { SignInView } from "./SignInView";

test("lists each demo persona as a demo identity, with no password field", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SignInView
        personas={[
          { username: "ayu", name: "Ayu Kartika Sari", roles: ["qualification-decider"] },
          { username: "citra", name: "Citra Maharani Putri", roles: [] },
          { username: "budi", name: "Budi Santoso", roles: ["auditor"] },
          { username: "dewi", name: "Dewi Anggraini Lestari", roles: ["qualification-approver"] },
          { username: "eko", name: "Eko Prasetyo Wijaya", roles: ["qualification-witness"] },
        ]}
        action={() => {}}
      />
    </NextIntlClientProvider>,
  );

  expect(screen.getByText(/identitas demo/)).toBeDefined();
  expect(screen.getByRole("button", { name: "Masuk sebagai Ayu Kartika Sari" })).toBeDefined();
  expect(screen.getByRole("button", { name: "Masuk sebagai Citra Maharani Putri" })).toBeDefined();
  expect(screen.getByText("Pemutus")).toBeDefined();
  expect(screen.getByRole("button", { name: "Masuk sebagai Dewi Anggraini Lestari" })).toBeDefined();
  expect(screen.getByText("Penyetuju")).toBeDefined();
  expect(screen.getByRole("button", { name: "Masuk sebagai Eko Prasetyo Wijaya" })).toBeDefined();
  expect(screen.getByText("Saksi")).toBeDefined();
  // Only the deciding role decides: another role reads, as no role does.
  expect(screen.getAllByText("Pembaca")).toHaveLength(2);
  expect(document.querySelector("input[type=password]")).toBeNull();
});

test("preserves validated nextPath in hidden input and guards empty personas", () => {
  const { unmount } = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SignInView
        personas={[{ username: "ayu", name: "Ayu Kartika Sari", roles: ["qualification-decider"] }]}
        action={() => {}}
        nextPath="/runs/r1/protocol"
      />
    </NextIntlClientProvider>,
  );
  const nextInput = document.querySelector('input[name="next"]') as HTMLInputElement | null;
  expect(nextInput?.value).toBe("/runs/r1/protocol");
  unmount();

  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SignInView personas={[]} action={() => {}} />
    </NextIntlClientProvider>,
  );
  expect(screen.getByText("Belum ada persona demo yang tersedia.")).toBeDefined();
});

test("renders OIDC sign-in button in oidcMode without demo persona cards", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SignInView
        personas={[]}
        action={() => {}}
        oidcMode
        oidcLoginHref="/api/auth/login?next=%2Fruns%2Fr1"
      />
    </NextIntlClientProvider>,
  );
  const link = screen.getByRole("link", { name: "Masuk dengan Keycloak" }) as HTMLAnchorElement;
  expect(link.getAttribute("href")).toBe("/api/auth/login?next=%2Fruns%2Fr1");
  expect(document.querySelector("input[type=password]")).toBeNull();
});

test("renders all active role chips and non-conflated role descriptions for multi-role personas", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SignInView
        personas={[
          {
            username: "ayu",
            name: "Ayu Kartika Sari",
            roles: ["qualification-decider", "qualification-executor"],
          },
          {
            username: "rani",
            name: "Rani Putri",
            roles: ["qualification-decider"],
          },
        ]}
        action={() => {}}
      />
    </NextIntlClientProvider>,
  );

  const items = screen.getAllByRole("listitem");
  const ayuCard = items[0]!;
  expect(ayuCard.textContent).toContain("Pemutus");
  expect(ayuCard.textContent).toContain("Pelaksana");
  expect(ayuCard.textContent).toContain(messages.signin.roleDesc.canDecide);
  expect(ayuCard.textContent).toContain(messages.signin.roleDesc.canExecute);
  expect(ayuCard.closest("ul")?.parentElement?.className).not.toContain("max-w-4xl");
  expect(within(ayuCard).getByText("Pemutus").className).toContain("h-5");
  expect(within(ayuCard).getByText("Pelaksana").className).toContain("h-5");

  const raniCard = items[1]!;
  expect(raniCard.textContent).toContain("Pemutus");
  expect(raniCard.textContent).not.toContain("Pelaksana");
  expect(raniCard.textContent).toContain(messages.signin.roleDesc.canDecide);
  expect(raniCard.textContent).not.toContain("eksekusi");
  expect(within(raniCard).getByText("Pemutus").className).toContain("h-5");
});

test("shows localized OIDC error alert when oidcError is passed", () => {
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <SignInView
        personas={[]}
        action={() => {}}
        oidcMode
        oidcError="oidc_unavailable"
      />
    </NextIntlClientProvider>,
  );
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain(messages.signin.oidcErrors.oidc_unavailable);
});
