import { createHash, randomUUID } from "node:crypto";
import { documentBlobUri } from "@starter/service-clients/blob-uri";
import type { NextResponse } from "next/server";
import { currentCaller, hasRole } from "@/lib/access/identity";
import { errorResponse, jsonNoStore } from "@/lib/http";
import { sendJobRequested } from "@/lib/inngest";
import { getServerDeps } from "@/lib/server-deps";
import { parseJobUpload } from "@/lib/upload";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<NextResponse> {
  const deps = getServerDeps();
  const caller = currentCaller(request, deps.env);
  if (caller === null) {
    return errorResponse(401, "UNAUTHENTICATED", "Authentication required");
  }
  if (!hasRole(caller, "requester")) {
    return errorResponse(403, "FORBIDDEN_ROLE", "Role 'requester' is required");
  }

  const upload = await parseJobUpload(request);
  if (!upload.ok) {
    if (upload.error.status === 400) {
      return errorResponse(400, upload.error.code, upload.error.message, upload.error.issues);
    }
    return errorResponse(upload.error.status, upload.error.code, upload.error.message);
  }

  const sha256 = createHash("sha256").update(upload.value.bytes).digest("hex");
  const candidateJobId = randomUUID();
  const blobUri = documentBlobUri(caller.tenantId, candidateJobId, upload.value.extension);
  const idempotencyKey = request.headers.get("idempotency-key")?.trim() || randomUUID();

  const registerResult = await deps.agentApi.registerJob(
    caller,
    {
      job_id: candidateJobId,
      tenant_id: caller.tenantId,
      document_blob_uri: blobUri,
      document_sha256: sha256,
      subtotal_amount: upload.value.subtotalAmount,
      tax_amount: upload.value.taxAmount,
      total_amount: upload.value.totalAmount,
    },
    idempotencyKey,
  );

  if (!registerResult.ok) {
    if (
      registerResult.error.retriable ||
      registerResult.error.code === "INVALID_RESPONSE" ||
      registerResult.error.code === "TIMEOUT"
    ) {
      return errorResponse(502, "UPSTREAM_UNAVAILABLE", "Agent API is unavailable");
    }
    return errorResponse(
      registerResult.error.status ?? 502,
      registerResult.error.code,
      registerResult.error.message,
    );
  }

  const effectiveJobId = registerResult.value.job_id;
  if (!registerResult.value.created && registerResult.value.dispatched) {
    return jsonNoStore({ jobId: effectiveJobId, status: "queued" }, 202);
  }

  const effectiveBlobUri = documentBlobUri(caller.tenantId, effectiveJobId, upload.value.extension);
  try {
    await deps.blobStore.put(effectiveBlobUri, upload.value.bytes);
    await sendJobRequested(deps.inngestSender, {
      jobId: effectiveJobId,
      tenantId: caller.tenantId,
      requesterId: caller.actorId,
      documentBlobUri: effectiveBlobUri,
      documentSha256: sha256,
      subtotalAmount: upload.value.subtotalAmount,
      taxAmount: upload.value.taxAmount,
      totalAmount: upload.value.totalAmount,
    });
  } catch {
    return errorResponse(502, "UPSTREAM_UNAVAILABLE", "Failed to store document or dispatch job");
  }

  const markResult = await deps.agentApi.markDispatched(caller, effectiveJobId);
  if (!markResult.ok) {
    return errorResponse(502, "UPSTREAM_UNAVAILABLE", "Failed to record job dispatch");
  }

  return jsonNoStore({ jobId: effectiveJobId, status: "queued" }, 202);
}
