import { NextResponse } from "next/server";

import { POSITIVE_INT_RE, proxyApi } from "@/lib/apiProxy";

/** Auth-forwarding proxy for cancelling a queued upload/analysis job (`POST /uploads/{job_id}/cancel`). */
export async function POST(
  request: Request,
  context: { params: Promise<{ jobId: string }> },
): Promise<Response> {
  const { jobId } = await context.params;
  if (!POSITIVE_INT_RE.test(jobId)) {
    return NextResponse.json({ detail: "Invalid jobId" }, { status: 400 });
  }
  return proxyApi(`/uploads/${jobId}/cancel`, { method: "POST" }, request);
}
