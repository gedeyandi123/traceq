import { describe, expect, test, vi } from "vitest";

const { redirectMock } = vi.hoisted(() => ({
  redirectMock: vi.fn(() => {
    throw new Error("NEXT_REDIRECT");
  }),
}));

vi.mock("next/navigation", () => ({
  redirect: redirectMock,
}));

import EquipmentPage from "./page";

describe("/equipment route redirect (UX-10)", () => {
  test("redirects /equipment to canonical root /", async () => {
    await expect(EquipmentPage()).rejects.toThrow("NEXT_REDIRECT");
    expect(redirectMock).toHaveBeenCalledWith("/");
  });
});
