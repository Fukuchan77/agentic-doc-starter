import type { NextResponse } from "next/server";
import { currentCaller, hasRole } from "@/lib/access/identity";
import { errorResponse, jsonNoStore } from "@/lib/http";
import { getServerDeps } from "@/lib/server-deps";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  const deps = getServerDeps();
  const caller = currentCaller(request, deps.env);
  if (caller === null) {
    return errorResponse(401, "UNAUTHENTICATED", "Authentication required");
  }
  if (!hasRole(caller, "approver")) {
    return errorResponse(403, "FORBIDDEN_ROLE", "Role 'approver' is required");
  }

  const result = await deps.agentApi.listPending(caller);
  if (!result.ok) {
    return errorResponse(502, "UPSTREAM_UNAVAILABLE", "Agent API is unavailable");
  }

  const items = result.value.map((item) => ({
    jobId: item.job_id,
    requesterId: item.requester_id,
    proposal: item.proposal,
    approvalToken: item.approval_token,
    awaitingSince: item.awaiting_since,
    isOwnJob: item.is_own_job,
  }));

  return jsonNoStore(items, 200);
}
