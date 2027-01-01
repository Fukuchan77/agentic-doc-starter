import type { JobRequestedEvent } from "@starter/schemas/workflows";
import type { DocumentProposal } from "@starter/service-clients/response-schemas";
import { type WorkflowDeps, workflowContext } from "../deps.ts";
import { type StepOutcome, stepFail, stepOk } from "./outcome.ts";
import type { ParsedDocumentOutput } from "./parse.ts";

export async function analyzeStep(
  deps: WorkflowDeps,
  event: JobRequestedEvent,
  parsed: ParsedDocumentOutput,
): Promise<StepOutcome<DocumentProposal>> {
  const result = await deps.agentApi.analyze(workflowContext(event), {
    job_id: event.jobId,
    tenant_id: event.tenantId,
    document_text: parsed.documentText,
    evidence_refs: [...parsed.evidenceRefs],
    subtotal_amount: event.subtotalAmount,
    tax_amount: event.taxAmount,
    total_amount: event.totalAmount,
  });

  if (!result.ok) {
    if (result.error.retriable) {
      throw new Error(`Agent API transient error (${result.error.code}): ${result.error.message}`);
    }
    return stepFail("ANALYSIS_REJECTED", result.error.message);
  }

  return stepOk(result.value);
}
