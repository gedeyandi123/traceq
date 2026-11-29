import { afterEach, describe, expect, it, vi } from "vitest";

const redirectMock = vi.fn((url: string) => {
  throw new Error(`REDIRECT:${url}`);
});

vi.mock("next/navigation", () => ({
  redirect: (url: string) => redirectMock(url),
}));

const cookieSetMock = vi.fn();
vi.mock("next/headers", () => ({
  cookies: async () => ({
    set: cookieSetMock,
    get: () => undefined,
    delete: () => undefined,
  }),
}));

import { signInAction } from "./actions";
import { signIn } from "./session";

const ORIGINAL_OIDC_CLIENT_ID = process.env.TRACEQ_OIDC_CLIENT_ID;

afterEach(() => {
  redirectMock.mockClear();
  cookieSetMock.mockClear();
  vi.unstubAllGlobals();
  if (ORIGINAL_OIDC_CLIENT_ID === undefined) delete process.env.TRACEQ_OIDC_CLIENT_ID;
  else process.env.TRACEQ_OIDC_CLIENT_ID = ORIGINAL_OIDC_CLIENT_ID;
});

describe("signIn & signInAction guards", () => {
  it("signIn returns false without calling fetch when OIDC mode is active", async () => {
    process.env.TRACEQ_OIDC_CLIENT_ID = "traceq-web";
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(signIn("ayu")).resolves.toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("signInAction refuses demo sign-in when OIDC mode is active and preserves valid next", async () => {
    process.env.TRACEQ_OIDC_CLIENT_ID = "traceq-web";
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const form = new FormData();
    form.set("username", "ayu");
    form.set("next", "/runs/r1");

    await expect(signInAction(form)).rejects.toThrow("REDIRECT:/signin?next=%2Fruns%2Fr1");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("signInAction strips /\\\\evil.com in next and redirects to / on demo sign-in", async () => {
    delete process.env.TRACEQ_OIDC_CLIENT_ID;
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ access_token: "tok", expires_in: 600 }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const form = new FormData();
    form.set("username", "ayu");
    form.set("next", "/\\evil.com");

    await expect(signInAction(form)).rejects.toThrow("REDIRECT:/");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(cookieSetMock).toHaveBeenCalledTimes(1);
  });
});
