import { NextResponse } from "next/server";

import { EQUIPMENT_TAG_RE, proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for Reference Vault status & job polling (`GET /equipment/{equipment}/vault`). */
export async function GET(
  _request: Request,
  context: { params: Promise<{ equipment: string }> },
): Promise<Response> {
  const { equipment } = await context.params;
  if (!EQUIPMENT_TAG_RE.test(equipment)) {
    return NextResponse.json({ detail: "Invalid equipment" }, { status: 400 });
  }
  return proxyApi(`/equipment/${encodeURIComponent(equipment)}/vault`, {
    method: "GET",
  });
}
