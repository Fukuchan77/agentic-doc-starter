import type { NextResponse } from "next/server";
import { currentCaller } from "@/lib/access/identity";
import { errorResponse, jsonNoStore } from "@/lib/http";
import { getServerDeps } from "@/lib/server-deps";

export const dynamic = "force-dynamic";

export async function GET(
  request: Request,
  context: { readonly params: Promise<{ readonly jobId: string }> },
): Promise<NextResponse> {
  const deps = getServerDeps();
  const caller = currentCaller(request, deps.env);
  if (caller === null) {
    return errorResponse(401, "UNAUTHENTICATED", "Authentication required");
  }

  const { jobId } = await context.params;
  const result = await deps.agentApi.getJob(caller, jobId);
  if (!result.ok) {
    if (result.error.status === 404 || result.error.status === 403) {
      return errorResponse(404, "JOB_NOT_FOUND", "Job not found");
    }
    return errorResponse(502, "UPSTREAM_UNAVAILABLE", "Agent API is unavailable");
  }

  const body: {
    jobId: string;
    status: string;
    failure?: { code: string; message: string };
  } = {
    jobId: result.value.job_id,
    status: result.value.status,
  };
  if (result.value.failure !== null) {
    body.failure = result.value.failure;
  }

  return jsonNoStore(body, 200);
}
