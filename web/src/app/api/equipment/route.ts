import { proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for Equipment registration (`POST /equipment`). */
export async function POST(request: Request): Promise<Response> {
  return proxyApi(
    "/equipment",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: await request.text(),
    },
    request,
  );
}
