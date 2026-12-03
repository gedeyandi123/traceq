import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/auth/session", () => ({
  bearerHeaders: vi.fn(async () => ({ authorization: "Bearer test-token" })),
}));

import { GET } from "./route";

describe("GET /api/audit/access-reviews/[exportId]/pdf", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each(["0", "-1", "1.5", "abc"])("returns 400 for invalid exportId (%s)", async (exportId) => {
    const res = await GET(new Request("http://localhost/api/audit/access-reviews/x/pdf"), {
      params: Promise.resolve({ exportId }),
    });
    expect(res.status).toBe(400);
  });

  it("forwards bearer headers and streams PDF with no-store cache headers", async () => {
    const fetchMock = vi.fn(async () => {
      return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46]), {
        status: 200,
        headers: {
          "content-type": "application/pdf",
          "content-disposition": 'inline; filename="access-review-7.pdf"',
        },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await GET(new Request("http://localhost/api/audit/access-reviews/7/pdf"), {
      params: Promise.resolve({ exportId: "7" }),
    });

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/audit\/access-reviews\/7\/pdf$/),
      expect.objectContaining({
        method: "GET",
        headers: { authorization: "Bearer test-token" },
        cache: "no-store",
      }),
    );
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("application/pdf");
    expect(res.headers.get("content-disposition")).toBe('inline; filename="access-review-7.pdf"');
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(res.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it.each([401, 404, 409])("preserves upstream %i status on failure", async (status) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"nope"}', { status })),
    );

    const res = await GET(new Request("http://localhost/api/audit/access-reviews/9/pdf"), {
      params: Promise.resolve({ exportId: "9" }),
    });

    expect(res.status).toBe(status);
    expect(res.headers.get("cache-control")).toBe("no-store");
  });
});
