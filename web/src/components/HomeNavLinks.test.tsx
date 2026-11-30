import { render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { HomeNavLinks } from "./HomeNavLinks";

let mockPathname: string | null = "/";

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
}));

function renderNav() {
  render(
    <HomeNavLinks
      ariaLabel="Navigasi utama"
      equipmentLabel="Daftar Equipment"
      runsLabel="Riwayat Analisis"
      auditLabel="Audit Trail"
    />,
  );
  return within(screen.getByRole("navigation", { name: "Navigasi utama" }));
}

test("marks Daftar Equipment active on / and nested /equipment/* routes", () => {
  mockPathname = "/";
  const nav = renderNav();
  const equipment = nav.getByRole("link", { name: "Daftar Equipment" });
  const runs = nav.getByRole("link", { name: "Riwayat Analisis" });
  const audit = nav.getByRole("link", { name: "Audit Trail" });

  expect(equipment.getAttribute("aria-current")).toBe("page");
  expect(equipment.className).toContain("bg-accent-soft");
  expect(equipment.className).toContain("text-accent");
  expect(runs.getAttribute("aria-current")).toBeNull();
  expect(audit.getAttribute("aria-current")).toBeNull();
});

test("marks Daftar Equipment active on /equipment and /equipment/[equipment]/documents", () => {
  mockPathname = "/equipment/TP-201/documents";
  const nav = renderNav();
  const equipment = nav.getByRole("link", { name: "Daftar Equipment" });
  const runs = nav.getByRole("link", { name: "Riwayat Analisis" });

  expect(equipment.getAttribute("aria-current")).toBe("page");
  expect(equipment.className).toContain("bg-accent-soft");
  expect(runs.getAttribute("aria-current")).toBeNull();
});

test("marks Riwayat Analisis active on /runs", () => {
  mockPathname = "/runs";
  const nav = renderNav();
  const runs = nav.getByRole("link", { name: "Riwayat Analisis" });
  const equipment = nav.getByRole("link", { name: "Daftar Equipment" });

  expect(runs.getAttribute("aria-current")).toBe("page");
  expect(runs.className).toContain("bg-accent-soft");
  expect(equipment.getAttribute("aria-current")).toBeNull();
});

test("marks Audit Trail active on /audit and leaves all inactive on /signin", () => {
  mockPathname = "/audit";
  const { unmount } = render(
    <HomeNavLinks
      ariaLabel="Navigasi utama"
      equipmentLabel="Daftar Equipment"
      runsLabel="Riwayat Analisis"
      auditLabel="Audit Trail"
    />,
  );
  expect(screen.getByRole("link", { name: "Audit Trail" }).getAttribute("aria-current")).toBe(
    "page",
  );
  unmount();

  mockPathname = "/signin";
  const nav = renderNav();
  for (const link of nav.getAllByRole("link")) {
    expect(link.getAttribute("aria-current")).toBeNull();
  }
});
