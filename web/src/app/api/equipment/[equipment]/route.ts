import { NextResponse } from "next/server";

import { EQUIPMENT_TAG_RE, proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for Equipment metadata updates (`PATCH /equipment/{equipment}`). */
export async function PATCH(
  request: Request,
  context: { params: Promise<{ equipment: string }> },
): Promise<Response> {
  const { equipment } = await context.params;
  if (!EQUIPMENT_TAG_RE.test(equipment)) {
    return NextResponse.json({ detail: "Invalid equipment" }, { status: 400 });
  }
  return proxyApi(
    `/equipment/${encodeURIComponent(equipment)}`,
    {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: await request.text(),
    },
    request,
  );
}
