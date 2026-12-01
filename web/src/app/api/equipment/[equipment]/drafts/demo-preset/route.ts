import { NextResponse } from "next/server";

import { EQUIPMENT_TAG_RE, proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for loading a configured demo draft PDF into an Equipment's
 * upload queue (`POST /equipment/{equipment}/drafts/demo-preset`). */
export async function POST(
  request: Request,
  context: { params: Promise<{ equipment: string }> },
): Promise<Response> {
  const { equipment } = await context.params;
  if (!EQUIPMENT_TAG_RE.test(equipment)) {
    return NextResponse.json({ detail: "Invalid equipment" }, { status: 400 });
  }
  const body = await request.text();
  return proxyApi(
    `/equipment/${encodeURIComponent(equipment)}/drafts/demo-preset`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body,
    },
    request,
  );
}
