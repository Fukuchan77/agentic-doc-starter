import { setTimeout as sleep } from "node:timers/promises";
import type { NextResponse } from "next/server";
import { z } from "zod";
import { currentCaller, hasRole } from "@/lib/access/identity";
import { errorResponse, jsonNoStore } from "@/lib/http";
import { sendApprovalDecided } from "@/lib/inngest";
import { getServerDeps } from "@/lib/server-deps";

export const dynamic = "force-dynamic";

const DecisionBodySchema = z.object({
  decision: z.enum(["approved", "rejected"]),
  approvalToken: z.string().min(1),
  comment: z.string().max(1000).optional(),
});

const MAX_SEND_ATTEMPTS = 3;
const SEND_RETRY_DELAY_MS = 200;

export async function POST(
  request: Request,
  context: { readonly params: Promise<{ readonly jobId: string }> },
): Promise<NextResponse> {
  const deps = getServerDeps();
  const caller = currentCaller(request, deps.env);
  if (caller === null) {
    return errorResponse(401, "UNAUTHENTICATED", "Authentication required");
  }
  if (!hasRole(caller, "approver")) {
    return errorResponse(403, "FORBIDDEN_ROLE", "Role 'approver' is required");
  }

  const rawBody: unknown = await request.json().catch(() => undefined);
  const parsed = DecisionBodySchema.safeParse(rawBody);
  if (!parsed.success) {
    return errorResponse(
      400,
      "INVALID_JOB_PAYLOAD",
      "Invalid approval decision payload",
      parsed.error.issues,
    );
  }

  const { jobId } = await context.params;
  const payload =
    parsed.data.comment !== undefined
      ? {
          job_id: jobId,
          tenant_id: caller.tenantId,
          decision: parsed.data.decision,
          approval_token: parsed.data.approvalToken,
          comment: parsed.data.comment,
        }
      : {
          job_id: jobId,
          tenant_id: caller.tenantId,
          decision: parsed.data.decision,
          approval_token: parsed.data.approvalToken,
        };

  const result = await deps.agentApi.decide(caller, payload);
  if (!result.ok) {
    if (
      result.error.retriable ||
      result.error.code === "INVALID_RESPONSE" ||
      result.error.code === "TIMEOUT" ||
      result.error.status === null
    ) {
      return errorResponse(502, "UPSTREAM_UNAVAILABLE", "Agent API is unavailable");
    }
    return errorResponse(result.error.status, result.error.code, result.error.message);
  }

  let eventDelivered = false;
  for (let attempt = 1; attempt <= MAX_SEND_ATTEMPTS; attempt++) {
    if (attempt > 1) {
      await sleep(SEND_RETRY_DELAY_MS);
    }
    try {
      await sendApprovalDecided(deps.inngestSender, {
        jobId: result.value.job_id,
        tenantId: caller.tenantId,
        approverId: caller.actorId,
        decision: result.value.decision,
        ledgerHash: result.value.ledger_hash,
      });
      eventDelivered = true;
      break;
    } catch {
      // Retry up to MAX_SEND_ATTEMPTS with the same deduplication event id.
    }
  }

  if (!eventDelivered) {
    process.stderr.write(
      `${JSON.stringify({
        event: "approval_event_delivery_failed",
        jobId: result.value.job_id,
      })}\n`,
    );
  }

  return jsonNoStore(
    {
      jobId: result.value.job_id,
      decision: result.value.decision,
      ledgerHash: result.value.ledger_hash,
      recordedAt: result.value.recorded_at,
      eventDelivered,
    },
    200,
  );
}
