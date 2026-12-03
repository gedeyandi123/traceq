import { NextResponse } from "next/server";

import { API_URL } from "@/api/url";
import { bearerHeaders } from "@/auth/session";
import { POSITIVE_INT_RE } from "@/lib/apiProxy";

/** Auth-forwarding PDF proxy for Periodic User-Access Review exports (#548).
 * Validates `exportId` as a positive integer, attaches the httpOnly bearer token,
 * and streams the backend PDF response without caching. */
export async function GET(
  _request: Request,
  context: { params: Promise<{ exportId: string }> },
): Promise<Response> {
  const { exportId } = await context.params;
  if (!POSITIVE_INT_RE.test(exportId)) {
    return NextResponse.json({ detail: "Invalid exportId" }, { status: 400 });
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${API_URL}/audit/access-reviews/${exportId}/pdf`, {
      method: "GET",
      headers: await bearerHeaders(),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "Upstream API unavailable" }, { status: 502 });
  }

  if (!upstream.ok) {
    let bodyText = "";
    try {
      bodyText = await upstream.text();
    } catch {
      bodyText = "";
    }
    return new NextResponse(bodyText || null, {
      status: upstream.status,
      headers: {
        "content-type": upstream.headers.get("content-type") ?? "application/json",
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
  headers.set("cache-control", "no-store");
  headers.set("x-content-type-options", "nosniff");

  return new NextResponse(upstream.body, {
    status: 200,
    headers,
  });
}
