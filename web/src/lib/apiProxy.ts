import { NextResponse } from "next/server";

import { API_URL } from "@/api/url";
import { bearerHeaders } from "@/auth/session";

export const EQUIPMENT_TAG_RE = /^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$/;
export const POSITIVE_INT_RE = /^[1-9]\d*$/;

/** Auth-forwarding proxy to the FastAPI backend; bearer tokens never reach the browser. */
export async function proxyApi(
  upstreamPath: string,
  init: RequestInit & { duplex?: "half" } = {},
): Promise<Response> {
  let upstream: Response;
  try {
    const headers = new Headers(init.headers);
    const auth = await bearerHeaders();
    for (const [k, v] of Object.entries(auth)) {
      if (v !== undefined) headers.set(k, v);
    }
    upstream = await fetch(`${API_URL}${upstreamPath}`, {
      ...init,
      headers,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "Upstream API unavailable" }, { status: 502 });
  }
  const responseHeaders: Record<string, string> = {
    "content-type": upstream.headers.get("content-type") ?? "application/json",
    "cache-control": "no-store",
  };
  const retryAfter = upstream.headers.get("retry-after");
  if (retryAfter !== null) {
    responseHeaders["retry-after"] = retryAfter;
  }
  return new NextResponse(await upstream.text(), {
    status: upstream.status,
    headers: responseHeaders,
  });
}
