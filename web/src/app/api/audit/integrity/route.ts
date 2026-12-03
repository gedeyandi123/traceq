import { proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for on-demand Audit Trail hash-chain check (`GET /audit/integrity`). */
export async function GET(request: Request): Promise<Response> {
  return proxyApi("/audit/integrity", { method: "GET" }, request);
}
