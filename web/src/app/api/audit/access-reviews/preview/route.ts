import { NextResponse } from "next/server";

import { bearerHeaders } from "@/auth/session";
import { checkSameOrigin, proxyApi } from "@/lib/apiProxy";

const MAX_PREVIEW_BYTES = 512 * 1024 + 16_384;

/** Auth-forwarding proxy for Access Review preview (`POST /audit/access-reviews/preview`).
 * Enforces same-origin CSRF, bearer session presence, and bounded streaming body read
 * before buffering or forwarding to FastAPI. */
export async function POST(request: Request): Promise<Response> {
  const csrfRefusal = checkSameOrigin(request);
  if (csrfRefusal !== null) return csrfRefusal;

  const auth = await bearerHeaders();
  if (!auth.authorization) {
    return NextResponse.json({ detail: "Authentication required" }, { status: 401 });
  }

  const declared = request.headers.get("content-length");
  if (declared !== null && /^\d+$/.test(declared) && Number(declared) > MAX_PREVIEW_BYTES) {
    return NextResponse.json(
      { detail: "request payload passes the 512 KB roster size cap" },
      { status: 413 },
    );
  }

  let bodyBytes: Uint8Array;
  if (request.body === null) {
    bodyBytes = new Uint8Array(0);
  } else {
    const reader = request.body.getReader();
    const chunks: Uint8Array[] = [];
    let total = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) {
          total += value.byteLength;
          if (total > MAX_PREVIEW_BYTES) {
            await reader.cancel();
            return NextResponse.json(
              { detail: "request payload passes the 512 KB roster size cap" },
              { status: 413 },
            );
          }
          chunks.push(value);
        }
      }
    } catch {
      return NextResponse.json({ detail: "Failed to read request body" }, { status: 400 });
    }
    bodyBytes = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      bodyBytes.set(chunk, offset);
      offset += chunk.byteLength;
    }
  }

  const bodyText = new TextDecoder().decode(bodyBytes);
  return proxyApi(
    "/audit/access-reviews/preview",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: bodyText,
    },
    request,
  );
}
