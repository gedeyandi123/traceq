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

  it("forwards bearer headers and streams the PDF", async () => {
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
  });

  it("forwards If-None-Match and copies etag and upstream cache-control", async () => {
    const fetchMock = vi.fn(async () => {
      return new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46]), {
        status: 200,
        headers: {
          "content-type": "application/pdf",
          etag: '"abc.t1.1.0.typst0.15.2"',
          "cache-control": "private, max-age=300",
        },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await GET(
      new Request("http://localhost/api/protocols/7/pdf", {
        headers: { "if-none-match": '"old"' },
      }),
      { params: Promise.resolve({ protocolId: "7" }) },
    );

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/protocols\/7\/pdf$/),
      expect.objectContaining({
        headers: {
          authorization: "Bearer test-token",
          "if-none-match": '"old"',
        },
      }),
    );
    expect(res.status).toBe(200);
    expect(res.headers.get("etag")).toBe('"abc.t1.1.0.typst0.15.2"');
    expect(res.headers.get("cache-control")).toBe("private, max-age=300");
  });

  it("passes a 304 through with its etag and without a body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(null, {
            status: 304,
            headers: { etag: '"abc"', "cache-control": "private, max-age=300" },
          }),
      ),
    );

    const res = await GET(
      new Request("http://localhost/api/protocols/7/pdf", {
        headers: { "if-none-match": '"abc"' },
      }),
      { params: Promise.resolve({ protocolId: "7" }) },
    );

    expect(res.status).toBe(304);
    expect(res.headers.get("etag")).toBe('"abc"');
    expect(res.headers.get("cache-control")).toBe("private, max-age=300");
    expect(await res.text()).toBe("");
  });

  it("falls back to private no-cache when upstream sends no cache-control", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(new Uint8Array([0x25]), { status: 200 })),
    );
    const res = await GET(new Request("http://localhost/api/protocols/7/pdf"), {
      params: Promise.resolve({ protocolId: "7" }),
    });
    expect(res.headers.get("cache-control")).toBe("private, no-cache");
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

  it("never relays a non-JSON upstream error body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response("<html><script>x</script></html>", {
            status: 502,
            headers: { "content-type": "text/html" },
          }),
      ),
    );

    const res = await GET(new Request("http://localhost/api/protocols/7/pdf"), {
      params: Promise.resolve({ protocolId: "7" }),
    });

    expect(res.status).toBe(502);
    expect(res.headers.get("content-type")).toBe("application/json");
    expect(await res.text()).not.toContain("<html>");
  });

  it("relays a JSON upstream error body unchanged", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response('{"detail":"nope"}', {
            status: 409,
            headers: { "content-type": "application/json" },
          }),
      ),
    );
    const res = await GET(new Request("http://localhost/api/protocols/7/pdf"), {
      params: Promise.resolve({ protocolId: "7" }),
    });
    expect(await res.text()).toBe('{"detail":"nope"}');
  });
});
