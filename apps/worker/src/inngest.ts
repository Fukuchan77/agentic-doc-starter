import {
  JobApprovalDecidedEventSchema,
  JobRequestedEventSchema,
} from "@starter/schemas/workflows";
import { Inngest } from "inngest";

export const inngest = new Inngest({ id: "agentic-doc-starter" });

/**
 * Durable document review workflow (ADR-0005):
 * 1. Parse via services/doc
 * 2. Analyze & run deterministic rules via services/api
 * 3. Suspend up to 7 days for HITL approval via step.waitForEvent
 * 4. Commit approved outcome idempotently
 */
export const documentReviewWorkflow = inngest.createFunction(
  { id: "document-review-workflow", retries: 3 },
  { event: "job/requested" },
  async ({ event, step }) => {
    const requested = JobRequestedEventSchema.parse(event.data);

    const parsedDoc = await step.run("parse-document", async () => {
      return {
        jobId: requested.jobId,
        documentSha256: requested.documentSha256,
        extractedText: "Stub parsed document content (wire to services/doc).",
      };
    });

    const proposal = await step.run("analyze-document", async () => {
      return {
        jobId: parsedDoc.jobId,
        requiresHitl: true,
      };
    });

    if (proposal.requiresHitl) {
      const decisionEvent = await step.waitForEvent("await-hitl-approval", {
        event: "job/approval.decided",
        match: "data.jobId",
        timeout: "7d",
      });

      if (!decisionEvent) {
        return { jobId: requested.jobId, status: "expired" as const };
      }

      const decision = JobApprovalDecidedEventSchema.parse(decisionEvent.data);
      if (decision.decision === "rejected") {
        return { jobId: requested.jobId, status: "rejected" as const };
      }
    }

    return step.run("commit-approved-result", async () => {
      return { jobId: requested.jobId, status: "completed" as const };
    });
  },
);
