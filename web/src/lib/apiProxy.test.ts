import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/auth/session", () => ({
  bearerHeaders: vi.fn(async () => ({ authorization: "Bearer test-token" })),
}));

import { proxyApi } from "./apiProxy";

describe("proxyApi CSRF & streaming", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("rejects cross-site Sec-Fetch-Site and mismatched Origin on mutating requests with 403", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const crossSiteReq = new Request("http://127.0.0.1:3000/api/equipment", {
      method: "POST",
      headers: { "sec-fetch-site": "cross-site" },
    });
    const res1 = await proxyApi("/equipment", { method: "POST" }, crossSiteReq);
    expect(res1.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();

    const badOriginReq = new Request("http://127.0.0.1:3000/api/equipment", {
      method: "POST",
      headers: { origin: "https://evil.example.com" },
    });
    const res2 = await proxyApi("/equipment", { method: "POST" }, badOriginReq);
    expect(res2.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards same-origin POST and streams upstream body", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ ok: true }), {
          status: 201,
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const req = new Request("http://127.0.0.1:3000/api/equipment", {
      method: "POST",
      headers: {
        "sec-fetch-site": "same-origin",
        origin: "http://127.0.0.1:3000",
      },
    });
    const res = await proxyApi("/equipment", { method: "POST" }, req);
    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
