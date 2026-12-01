import { NextResponse } from "next/server";

import { EQUIPMENT_TAG_RE, proxyApi } from "@/lib/apiProxy";

const ALLOWED_CONTENT_TYPES = new Set([
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/octet-stream",
]);

/** Auth-forwarding proxy for Reference Vault document upload (`POST /equipment/{equipment}/vault/documents`). */
export async function POST(
  request: Request,
  context: { params: Promise<{ equipment: string }> },
): Promise<Response> {
  const { equipment } = await context.params;
  if (!EQUIPMENT_TAG_RE.test(equipment)) {
    return NextResponse.json({ detail: "Invalid equipment" }, { status: 400 });
  }
  const rawContentType = (request.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase() ?? "";
  if (!ALLOWED_CONTENT_TYPES.has(rawContentType)) {
    return NextResponse.json({ detail: "Unsupported media type" }, { status: 415 });
  }
  const url = new URL(request.url);
  const query = url.searchParams.toString();
  const suffix = query ? `?${query}` : "";
  return proxyApi(
    `/equipment/${encodeURIComponent(equipment)}/vault/documents${suffix}`,
    {
      method: "POST",
      headers: { "content-type": rawContentType },
      body: request.body,
      duplex: "half",
    },
    request,
  );
}
