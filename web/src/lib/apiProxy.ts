import { NextResponse } from "next/server";

import { API_URL } from "@/api/url";
import { publicOrigin } from "@/auth/oidc";
import { bearerHeaders } from "@/auth/session";

export const EQUIPMENT_TAG_RE = /^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$/;
export const POSITIVE_INT_RE = /^[1-9]\d*$/;

function isMutatingMethod(method: string | undefined): boolean {
  const m = (method ?? "GET").toUpperCase();
  return m !== "GET" && m !== "HEAD" && m !== "OPTIONS";
}

function checkSameOrigin(request: Request): Response | null {
  const secFetchSite = request.headers.get("sec-fetch-site")?.trim().toLowerCase();
  if (secFetchSite && secFetchSite !== "same-origin" && secFetchSite !== "none") {
    return NextResponse.json({ detail: "Cross-site request refused" }, { status: 403 });
  }
  const origin = request.headers.get("origin")?.trim();
  if (origin) {
    try {
      const reqOrigin = new URL(request.url).origin;
      const configuredOrigin = publicOrigin(reqOrigin);
      if (origin !== reqOrigin && origin !== configuredOrigin) {
        return NextResponse.json({ detail: "Origin mismatch" }, { status: 403 });
      }
    } catch {
      return NextResponse.json({ detail: "Invalid request origin" }, { status: 403 });
    }
  }
  return null;
}

/** Auth-forwarding proxy to the FastAPI backend; bearer tokens never reach the browser. */
export async function proxyApi(
  upstreamPath: string,
  init: RequestInit & { duplex?: "half" } = {},
  request?: Request,
): Promise<Response> {
  if (request && isMutatingMethod(init.method ?? request.method)) {
    const csrfRefusal = checkSameOrigin(request);
    if (csrfRefusal !== null) return csrfRefusal;
  }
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
      signal: init.signal ?? request?.signal,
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
  const body = upstream.status === 204 || upstream.status === 304 ? null : upstream.body;
  return new NextResponse(body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}
