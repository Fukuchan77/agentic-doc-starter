import type { JobRequestedEvent } from "@starter/schemas/workflows";
import type { Inngest } from "inngest";
import { type WorkflowDeps, workflowContext } from "./deps.ts";
import { jobApprovalDecidedEvent, jobRequestedEvent } from "./inngest.ts";
import { analyzeStep } from "./steps/analyze.ts";
import { commitStep } from "./steps/commit.ts";
import {
  awaitDecisionPlan,
  type LedgerDecisionEntry,
  MAX_POLL_ITERATIONS,
  resolveDecision,
} from "./steps/decision.ts";
import type { StepFailure } from "./steps/outcome.ts";
import { parseStep } from "./steps/parse.ts";
import {
  buildRetriesExhaustedFailure,
  markExpiredStep,
  startParsingStep,
  updateStatusStep,
} from "./steps/status.ts";

export type DocumentReviewResult =
  | { readonly status: "completed"; readonly jobId: string; readonly created: boolean }
  | { readonly status: "rejected"; readonly jobId: string }
  | { readonly status: "expired"; readonly jobId: string }
  | { readonly status: "skipped"; readonly jobId: string }
  | { readonly status: "failed"; readonly jobId: string; readonly failure: StepFailure };

async function fetchLedgerEntries(
  deps: WorkflowDeps,
  event: Pick<JobRequestedEvent, "jobId" | "tenantId" | "requesterId">,
): Promise<readonly LedgerDecisionEntry[]> {
  const result = await deps.agentApi.getLedger(workflowContext(event), event.jobId);
  if (!result.ok) {
    throw new Error(`Ledger check failed (${result.error.code}): ${result.error.message}`);
  }
  return result.value.entries.map((entry) => ({ decision: entry.decision }));
}

export function createDocumentReviewWorkflow(client: Inngest, deps: WorkflowDeps) {
  return client.createFunction(
    {
      id: "document-review-workflow",
      retries: 3,
      // One live run per job: a run stays active while it waits for approval.
      singleton: { key: 'event.data.tenantId + "/" + event.data.jobId', mode: "skip" },
      triggers: [jobRequestedEvent],
    },
    async ({ event, step }): Promise<DocumentReviewResult> => {
      const data = event.data;
      let currentStepId = "mark-parsing";

      try {
        currentStepId = "mark-parsing";
        const claim = await step.run("mark-parsing", () => startParsingStep(deps, data));
        if (!claim.started) {
          return { status: "skipped", jobId: data.jobId };
        }

        currentStepId = "parse-document";
        const parsedOutcome = await step.run("parse-document", () => parseStep(deps, data));
        if (!parsedOutcome.ok) {
          currentStepId = "mark-failed";
          await step.run("mark-failed", () =>
            updateStatusStep(deps, data, "failed", parsedOutcome.failure),
          );
          return { status: "failed", jobId: data.jobId, failure: parsedOutcome.failure };
        }

        currentStepId = "mark-analyzing";
        await step.run("mark-analyzing", () => updateStatusStep(deps, data, "analyzing"));

        currentStepId = "analyze-document";
        const analysisOutcome = await step.run("analyze-document", () =>
          analyzeStep(deps, data, parsedOutcome.value),
        );
        if (!analysisOutcome.ok) {
          currentStepId = "mark-failed";
          await step.run("mark-failed", () =>
            updateStatusStep(deps, data, "failed", analysisOutcome.failure),
          );
          return { status: "failed", jobId: data.jobId, failure: analysisOutcome.failure };
        }

        currentStepId = "mark-awaiting-approval";
        const awaitingJob = await step.run("mark-awaiting-approval", () =>
          updateStatusStep(deps, data, "awaiting_approval"),
        );
        const awaitingSince = awaitingJob.awaiting_since ?? deps.now().toISOString();

        for (let iteration = 1; iteration <= MAX_POLL_ITERATIONS; iteration++) {
          const plan = awaitDecisionPlan(awaitingSince, deps.now(), iteration - 1);
          if (plan.done) {
            break;
          }

          currentStepId = `wait-decision-${iteration}`;
          const decisionEvent = await step.waitForEvent(currentStepId, {
            event: jobApprovalDecidedEvent,
            timeout: `${plan.timeoutSeconds}s`,
            if: "event.data.jobId == async.data.jobId",
          });

          currentStepId = `check-ledger-${iteration}`;
          const ledgerEntries = await step.run(currentStepId, () => fetchLedgerEntries(deps, data));

          const afterPlan = awaitDecisionPlan(awaitingSince, deps.now(), iteration);
          const resolution = resolveDecision({
            receivedEvent: decisionEvent !== null,
            ledgerEntries,
            isExpired: afterPlan.done,
          });

          if (resolution.action === "commit") {
            currentStepId = "commit-job";
            const committed = await step.run("commit-job", () => commitStep(deps, data));
            return { status: "completed", jobId: data.jobId, created: committed.created };
          }
          if (resolution.action === "rejected") {
            currentStepId = "mark-rejected";
            await step.run("mark-rejected", () => updateStatusStep(deps, data, "rejected"));
            return { status: "rejected", jobId: data.jobId };
          }
          if (resolution.action === "failed") {
            currentStepId = "mark-failed";
            await step.run("mark-failed", () =>
              updateStatusStep(deps, data, "failed", resolution.failure),
            );
            return { status: "failed", jobId: data.jobId, failure: resolution.failure };
          }
          if (resolution.action === "expired") {
            return await handleExpiration(deps, data, (id, fn) => step.run(id, fn));
          }
        }

        return await handleExpiration(deps, data, (id, fn) => step.run(id, fn));
      } catch (error: unknown) {
        const failure = buildRetriesExhaustedFailure(currentStepId, error);
        await step.run("mark-failed", () => updateStatusStep(deps, data, "failed", failure));
        return { status: "failed", jobId: data.jobId, failure };
      }
    },
  );
}

async function handleExpiration(
  deps: WorkflowDeps,
  data: JobRequestedEvent,
  runStep: <T>(id: string, fn: () => Promise<T>) => Promise<unknown>,
): Promise<DocumentReviewResult> {
  const expireResult = (await runStep("mark-expired", () => markExpiredStep(deps, data))) as {
    readonly expired: boolean;
    readonly conflict: boolean;
  };
  if (!expireResult.conflict) {
    return { status: "expired", jobId: data.jobId };
  }

  const recheckEntries = (await runStep("recheck-ledger-after-expire", () =>
    fetchLedgerEntries(deps, data),
  )) as readonly LedgerDecisionEntry[];
  const recheckResolution = resolveDecision({
    receivedEvent: false,
    ledgerEntries: recheckEntries,
    isExpired: true,
    expiredConflict: true,
  });

  if (recheckResolution.action === "commit") {
    const committed = (await runStep("commit-job", () => commitStep(deps, data))) as {
      readonly created: boolean;
    };
    return { status: "completed", jobId: data.jobId, created: committed.created };
  }
  if (recheckResolution.action === "rejected") {
    await runStep("mark-rejected", () => updateStatusStep(deps, data, "rejected"));
    return { status: "rejected", jobId: data.jobId };
  }
  const failure: StepFailure =
    recheckResolution.action === "failed"
      ? recheckResolution.failure
      : {
          code: "LEDGER_ENTRY_MISSING",
          message: "Expiration conflicted but no ledger entry was found",
        };
  await runStep("mark-failed", () => updateStatusStep(deps, data, "failed", failure));
  return { status: "failed", jobId: data.jobId, failure };
}
