import { afterEach, describe, expect, it, vi } from "vitest";

const { bearerMock } = vi.hoisted(() => ({
  bearerMock: vi.fn<() => Promise<Record<string, string>>>(async () => ({
    authorization: "Bearer test-token",
  })),
}));

vi.mock("@/auth/session", () => ({
  bearerHeaders: bearerMock,
}));

import { POST } from "./route";

describe("POST /api/audit/access-reviews/preview", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    bearerMock.mockResolvedValue({ authorization: "Bearer test-token" });
  });

  it("refuses cross-site requests with 403 before reading body", async () => {
    const res = await POST(
      new Request("http://127.0.0.1:3000/api/audit/access-reviews/preview", {
        method: "POST",
        headers: { "sec-fetch-site": "cross-site" },
        body: "{}",
      }),
    );
    expect(res.status).toBe(403);
  });

  it("returns 401 when no bearer session cookie is present", async () => {
    bearerMock.mockResolvedValue({});
    const res = await POST(
      new Request("http://127.0.0.1:3000/api/audit/access-reviews/preview", {
        method: "POST",
        headers: { "sec-fetch-site": "same-origin" },
        body: "{}",
      }),
    );
    expect(res.status).toBe(401);
  });

  it("rejects oversized streaming payloads with 413 without calling upstream", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new Uint8Array(300_000));
        controller.enqueue(new Uint8Array(300_000));
        controller.close();
      },
    });

    const reqInit: RequestInit & { duplex: "half" } = {
      method: "POST",
      headers: { "sec-fetch-site": "same-origin", "content-type": "application/json" },
      body: stream,
      duplex: "half",
    };
    const res = await POST(
      new Request("http://127.0.0.1:3000/api/audit/access-reviews/preview", reqInit),
    );
    expect(res.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards valid bounded preview request with bearer header", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ content_hash: "a".repeat(64) }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const res = await POST(
      new Request("http://127.0.0.1:3000/api/audit/access-reviews/preview", {
        method: "POST",
        headers: { "sec-fetch-site": "same-origin", "content-type": "application/json" },
        body: JSON.stringify({ from_at: "2026-11-01T00:00:00Z", to_at: "2026-12-01T00:00:00Z" }),
      }),
    );
    expect(res.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
