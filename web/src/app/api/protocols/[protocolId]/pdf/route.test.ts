import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/auth/session", () => ({
  bearerHeaders: vi.fn(async () => ({ authorization: "Bearer test-token" })),
}));

import { GET } from "./route";

describe("GET /api/protocols/[protocolId]/pdf", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each(["0", "-2", "abc", "1.5"])(
    "returns 400 for invalid protocolId (%s)",
    async (protocolId) => {
      const res = await GET(new Request("http://localhost/api/protocols/x/pdf"), {
        params: Promise.resolve({ protocolId }),
      });
      expect(res.status).toBe(400);
    },
  );

  it("forwards bearer headers and streams PDF with no-store cache headers", async () => {
    const fetchMock = vi.fn(async () => {
      return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46]), {
        status: 200,
        headers: {
          "content-type": "application/pdf",
          "content-disposition": 'attachment; filename="protocol-TP-201-7.pdf"',
        },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await GET(new Request("http://localhost/api/protocols/7/pdf"), {
      params: Promise.resolve({ protocolId: "7" }),
    });

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/protocols\/7\/pdf$/),
      expect.objectContaining({
        method: "GET",
        headers: { authorization: "Bearer test-token" },
        cache: "no-store",
      }),
    );
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("application/pdf");
    expect(res.headers.get("content-disposition")).toBe(
      'attachment; filename="protocol-TP-201-7.pdf"',
    );
    expect(res.headers.get("cache-control")).toBe("no-store");
  });

  it.each([401, 403, 404, 409])("preserves upstream %i status on failure", async (status) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"nope"}', { status })),
    );

    const res = await GET(new Request("http://localhost/api/protocols/7/pdf"), {
      params: Promise.resolve({ protocolId: "7" }),
    });

    expect(res.status).toBe(status);
    expect(res.headers.get("cache-control")).toBe("no-store");
  });
});
