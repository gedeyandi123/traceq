import { proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for Access Review preview (`POST /audit/access-reviews/preview`). */
export async function POST(request: Request): Promise<Response> {
  return proxyApi(
    "/audit/access-reviews/preview",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: await request.text(),
    },
    request,
  );
}
