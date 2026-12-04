import { render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { AuditSubNav } from "./AuditSubNav";

let mockPathname: string | null = "/audit";

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
}));

function renderSubNav() {
  render(
    <AuditSubNav
      ariaLabel="Navigasi Audit"
      trailLabel="Audit Trail"
      accessReviewLabel="Tinjauan Akses Pengguna"
    />,
  );
  return within(screen.getByRole("navigation", { name: "Navigasi Audit" }));
}

test("marks Audit Trail tab active with aria-current=page on /audit", () => {
  mockPathname = "/audit";
  const nav = renderSubNav();
  const trail = nav.getByRole("link", { name: "Audit Trail" });
  const review = nav.getByRole("link", { name: "Tinjauan Akses Pengguna" });

  expect(nav.getByRole("link", { name: "Audit Trail" }).closest("nav")?.className).toContain(
    "tq-tabs-scroll",
  );
  expect(trail.getAttribute("href")).toBe("/audit");
  expect(review.getAttribute("href")).toBe("/audit/access-review");
  expect(trail.getAttribute("aria-current")).toBe("page");
  expect(trail.className).toContain("bg-accent-soft");
  expect(trail.className).toContain("border-accent");
  expect(review.getAttribute("aria-current")).toBeNull();
});

test("marks Tinjauan Akses Pengguna tab active with aria-current=page on /audit/access-review", () => {
  mockPathname = "/audit/access-review";
  const nav = renderSubNav();
  const trail = nav.getByRole("link", { name: "Audit Trail" });
  const review = nav.getByRole("link", { name: "Tinjauan Akses Pengguna" });

  expect(review.getAttribute("aria-current")).toBe("page");
  expect(review.className).toContain("bg-accent-soft");
  expect(trail.getAttribute("aria-current")).toBeNull();
});
