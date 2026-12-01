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

  it("treats loopback hostnames (localhost, 127.0.0.1, [::1]) on the same protocol and port as equivalent", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const pairs: Array<[string, string]> = [
      ["http://localhost:3000/api/equipment", "http://127.0.0.1:3000"],
      ["http://127.0.0.1:3000/api/equipment", "http://localhost:3000"],
      ["http://localhost:3000/api/equipment", "http://[::1]:3000"],
    ];

    for (const [reqUrl, origin] of pairs) {
      const req = new Request(reqUrl, {
        method: "POST",
        headers: { "sec-fetch-site": "same-origin", origin },
      });
      const res = await proxyApi("/equipment", { method: "POST" }, req);
      expect(res.status).toBe(200);
    }
    expect(fetchMock).toHaveBeenCalledTimes(pairs.length);
  });

  it("rejects loopback origins with mismatched port or protocol, or malformed origin", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const cases: Array<[string, string]> = [
      ["http://localhost:3000/api/equipment", "http://127.0.0.1:4000"],
      ["http://localhost:3000/api/equipment", "https://127.0.0.1:3000"],
      ["http://localhost:3000/api/equipment", "not-a-valid-origin"],
    ];

    for (const [reqUrl, origin] of cases) {
      const req = new Request(reqUrl, {
        method: "POST",
        headers: { origin },
      });
      const res = await proxyApi("/equipment", { method: "POST" }, req);
      expect(res.status).toBe(403);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
