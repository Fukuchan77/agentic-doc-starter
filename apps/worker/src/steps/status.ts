import type { JobRequestedEvent, JobStatus } from "@starter/schemas/workflows";
import type { JobStatusResponse } from "@starter/service-clients/response-schemas";
import { type WorkflowDeps, workflowContext } from "../deps.ts";
import type { StepFailure } from "./outcome.ts";

export const MAX_FAILURE_MESSAGE_LENGTH = 500;

export function truncateFailureMessage(message: string): string {
  return message.length > MAX_FAILURE_MESSAGE_LENGTH
    ? message.slice(0, MAX_FAILURE_MESSAGE_LENGTH)
    : message;
}

export function buildRetriesExhaustedFailure(stepId: string, error: unknown): StepFailure {
  const detail = error instanceof Error ? error.message : String(error);
  const rawMessage = `Step '${stepId}' failed after retries: ${detail}`;
  return {
    code: "STEP_RETRIES_EXHAUSTED",
    message: truncateFailureMessage(rawMessage),
  };
}

export async function updateStatusStep(
  deps: WorkflowDeps,
  event: Pick<JobRequestedEvent, "jobId" | "tenantId" | "requesterId">,
  status: JobStatus,
  failure?: StepFailure,
): Promise<JobStatusResponse> {
  const payload =
    status === "failed" && failure !== undefined
      ? {
          status,
          failure: {
            code: failure.code,
            message: truncateFailureMessage(failure.message),
          },
        }
      : { status };

  const result = await deps.agentApi.updateStatus(workflowContext(event), event.jobId, payload);
  if (!result.ok) {
    throw new Error(
      `Status update to '${status}' failed (${result.error.code}): ${result.error.message}`,
    );
  }
  return result.value;
}

/**
 * Claim the job for this run. A job that has moved past parsing belongs to another run
 * (a redelivered or replayed event), so this run must not write to it.
 */
export async function startParsingStep(
  deps: WorkflowDeps,
  event: Pick<JobRequestedEvent, "jobId" | "tenantId" | "requesterId">,
): Promise<{ readonly started: boolean }> {
  const result = await deps.agentApi.updateStatus(workflowContext(event), event.jobId, {
    status: "parsing",
  });
  if (!result.ok) {
    if (result.error.code === "INVALID_STATUS_TRANSITION") {
      return { started: false };
    }
    throw new Error(
      `Status update to 'parsing' failed (${result.error.code}): ${result.error.message}`,
    );
  }
  return { started: true };
}

export type ExpireStatusResult =
  | { readonly expired: true; readonly conflict: false; readonly job: JobStatusResponse }
  | { readonly expired: false; readonly conflict: true };

export async function markExpiredStep(
  deps: WorkflowDeps,
  event: Pick<JobRequestedEvent, "jobId" | "tenantId" | "requesterId">,
): Promise<ExpireStatusResult> {
  const result = await deps.agentApi.updateStatus(workflowContext(event), event.jobId, {
    status: "expired",
  });
  if (!result.ok) {
    if (result.error.status === 409) {
      return { expired: false, conflict: true };
    }
    throw new Error(
      `Status update to 'expired' failed (${result.error.code}): ${result.error.message}`,
    );
  }
  return { expired: true, conflict: false, job: result.value };
}
