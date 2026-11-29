import { NextResponse } from "next/server";

import { API_URL } from "@/api/url";
import { bearerHeaders } from "@/auth/session";

const POSITIVE_INT = /^[1-9]\d*$/;

/** Used only when the backend names no cache policy: revalidate every time, never share. */
const FALLBACK_CACHE_CONTROL = "private, no-cache";

/** Auth-forwarding PDF proxy for Approved Protocol PDF exports (Issue #457).
 * Validates `protocolId` as a positive integer, attaches the httpOnly bearer token, forwards
 * `If-None-Match` and passes the backend's `304`, `ETag` and `Cache-Control` through, so the
 * backend re-renders the PDF only when the Protocol, template or Typst changed. */
export async function GET(
  request: Request,
  context: { params: Promise<{ protocolId: string }> },
): Promise<Response> {
  const { protocolId } = await context.params;
  if (!POSITIVE_INT.test(protocolId)) {
    return NextResponse.json({ detail: "Invalid protocolId" }, { status: 400 });
  }

  const requestHeaders: Record<string, string> = { ...(await bearerHeaders()) };
  const ifNoneMatch = request.headers.get("if-none-match");
  if (ifNoneMatch) {
    requestHeaders["if-none-match"] = ifNoneMatch;
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${API_URL}/protocols/${protocolId}/pdf`, {
      method: "GET",
      headers: requestHeaders,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "Upstream API unavailable" }, { status: 502 });
  }

  if (upstream.status === 304) {
    const headers = new Headers();
    const etag = upstream.headers.get("etag");
    if (etag) headers.set("etag", etag);
    headers.set("cache-control", upstream.headers.get("cache-control") ?? FALLBACK_CACHE_CONTROL);
    return new NextResponse(null, { status: 304, headers });
  }

  if (!upstream.ok) {
    // Only a JSON error body is relayed; anything else (an HTML proxy page) becomes a plain JSON
    // detail, so the browser never renders upstream markup from our origin.
    const isJson = (upstream.headers.get("content-type") ?? "")
      .toLowerCase()
      .startsWith("application/json");
    const bodyText = isJson ? await upstream.text().catch(() => "") : "";
    return new NextResponse(bodyText || JSON.stringify({ detail: "Upstream error" }), {
      status: upstream.status,
      headers: {
        "content-type": "application/json",
        "cache-control": "no-store",
      },
    });
  }

  const headers = new Headers();
  headers.set("content-type", upstream.headers.get("content-type") ?? "application/pdf");
  const disposition = upstream.headers.get("content-disposition");
  if (disposition) {
    headers.set("content-disposition", disposition);
  }
  const etag = upstream.headers.get("etag");
  if (etag) {
    headers.set("etag", etag);
  }
  headers.set("cache-control", upstream.headers.get("cache-control") ?? FALLBACK_CACHE_CONTROL);

  return new NextResponse(upstream.body, {
    status: 200,
    headers,
  });
}
