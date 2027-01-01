import type { JobRequestedEvent } from "@starter/schemas/workflows";
import { type WorkflowDeps, workflowContext } from "../deps.ts";

export interface CommitStepOutput {
  readonly created: boolean;
  readonly committedAt: string;
}

export async function commitStep(
  deps: WorkflowDeps,
  event: Pick<JobRequestedEvent, "jobId" | "tenantId" | "requesterId">,
): Promise<CommitStepOutput> {
  const result = await deps.agentApi.commit(workflowContext(event), event.jobId);
  if (!result.ok) {
    throw new Error(`Commit failed (${result.error.code}): ${result.error.message}`);
  }
  return {
    created: result.value.created,
    committedAt: result.value.committed_at,
  };
}
