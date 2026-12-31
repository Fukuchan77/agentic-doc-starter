import type { StepFailure } from "./outcome.ts";

export const APPROVAL_DEADLINE_DAYS = 7;
export const APPROVAL_DEADLINE_MS = APPROVAL_DEADLINE_DAYS * 24 * 60 * 60 * 1000;
export const MAX_WAIT_SECONDS = 3600;
export const MAX_POLL_ITERATIONS = 168;

export interface AwaitDecisionPlan {
  readonly done: boolean;
  readonly timeoutSeconds: number;
  readonly deadlineIso: string;
}

export interface LedgerDecisionEntry {
  readonly decision: "approved" | "rejected";
}

export interface ResolveDecisionInput {
  readonly receivedEvent: boolean;
  readonly ledgerEntries: readonly LedgerDecisionEntry[];
  readonly isExpired: boolean;
  readonly expiredConflict?: boolean;
}

export type DecisionResolution =
  | { readonly action: "commit" }
  | { readonly action: "rejected" }
  | { readonly action: "expired" }
  | { readonly action: "continue" }
  | { readonly action: "failed"; readonly failure: StepFailure };

function toMs(value: string | Date): number {
  return value instanceof Date ? value.getTime() : Date.parse(value);
}

export function awaitDecisionPlan(
  awaitingSince: string | Date,
  now: string | Date,
  completedIterations = 0,
): AwaitDecisionPlan {
  const startMs = toMs(awaitingSince);
  const deadlineMs = startMs + APPROVAL_DEADLINE_MS;
  const deadlineIso = new Date(deadlineMs).toISOString();
  const nowMs = toMs(now);

  if (nowMs >= deadlineMs || completedIterations >= MAX_POLL_ITERATIONS) {
    return {
      done: true,
      timeoutSeconds: 0,
      deadlineIso,
    };
  }

  const remainingSeconds = Math.ceil((deadlineMs - nowMs) / 1000);
  return {
    done: false,
    timeoutSeconds: Math.min(MAX_WAIT_SECONDS, remainingSeconds),
    deadlineIso,
  };
}

export function resolveDecision(input: ResolveDecisionInput): DecisionResolution {
  const hasRejected = input.ledgerEntries.some((entry) => entry.decision === "rejected");
  const hasApproved = input.ledgerEntries.some((entry) => entry.decision === "approved");

  // Ledger is the sole source of truth for approval decisions.
  if (hasRejected) {
    return { action: "rejected" };
  }
  if (hasApproved) {
    return { action: "commit" };
  }

  if (input.receivedEvent || input.expiredConflict) {
    return {
      action: "failed",
      failure: {
        code: "LEDGER_ENTRY_MISSING",
        message: "Approval decision could not be verified in the audit ledger",
      },
    };
  }

  if (input.isExpired) {
    return { action: "expired" };
  }

  return { action: "continue" };
}
