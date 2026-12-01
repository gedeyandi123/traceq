import { NextResponse } from "next/server";

import { EQUIPMENT_TAG_RE, proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for loading demo preset corpus into Vault (`POST /demo/presets/{preset_equipment}/load-vault`). */
export async function POST(
  request: Request,
  context: { params: Promise<{ presetEquipment: string }> },
): Promise<Response> {
  const { presetEquipment } = await context.params;
  if (!EQUIPMENT_TAG_RE.test(presetEquipment)) {
    return NextResponse.json({ detail: "Invalid preset equipment" }, { status: 400 });
  }
  return proxyApi(
    `/demo/presets/${encodeURIComponent(presetEquipment)}/load-vault`,
    { method: "POST" },
    request,
  );
}
