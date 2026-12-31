import { z } from "zod";

/**
 * Engine-independent workflow & HITL contracts (leaf package discipline).
 * Workflow engine SDKs must never be imported here.
 */

export const JOB_REQUESTED_EVENT = "job/requested" as const;
export const JOB_APPROVAL_DECIDED_EVENT = "job/approval.decided" as const;

export const MoneyStrSchema = z
  .string()
  .regex(
    /^-?[0-9]{1,15}(\.[0-9]{1,4})?$/,
    "Monetary amounts must be decimal strings with at most 15 integer and 4 fraction digits",
  );

export const Sha256HexSchema = z
  .string()
  .regex(/^[a-f0-9]{64}$/, "Expected 64 lowercase hexadecimal characters");

export const JobStatusSchema = z.enum([
  "queued",
  "parsing",
  "analyzing",
  "awaiting_approval",
  "completed",
  "rejected",
  "expired",
  "failed",
]);

export const FailureCodeSchema = z.enum([
  "DOCUMENT_HASH_MISMATCH",
  "EVIDENCE_UNAVAILABLE",
  "DOCUMENT_TEXT_TOO_LONG",
  "DOCUMENT_PARSE_FAILED",
  "DOCUMENT_UNAVAILABLE",
  "ANALYSIS_REJECTED",
  "LEDGER_ENTRY_MISSING",
  "STEP_RETRIES_EXHAUSTED",
]);

export const ErrorCodeSchema = z.enum([
  "UNAUTHENTICATED",
  "FORBIDDEN_ROLE",
  "TENANT_MISMATCH",
  "JOB_NOT_FOUND",
  "VALIDATION_FAILED",
  "INVALID_STATUS_TRANSITION",
  "SEPARATION_OF_DUTIES_VIOLATION",
  "ALREADY_DECIDED",
  "APPROVAL_TOKEN_REPLAYED",
  "APPROVAL_TOKEN_INVALID",
  "JOB_NOT_AWAITING_APPROVAL",
  "JOB_NOT_READY",
  "IDEMPOTENCY_KEY_REUSED",
  "INTERNAL_ERROR",
  "UNSUPPORTED_FILE_TYPE",
  "FILE_TOO_LARGE",
  "INVALID_JOB_PAYLOAD",
  "UPSTREAM_UNAVAILABLE",
]);

export const EvidenceBoundingBoxSchema = z.object({
  page_number: z.number().int().min(1),
  x0: z.number().min(0).max(1),
  y0: z.number().min(0).max(1),
  x1: z.number().min(0).max(1),
  y1: z.number().min(0).max(1),
  snippet: z.string().max(500),
});

export const DeterministicCheckSchema = z.object({
  rule_code: z.string().min(1),
  status: z.enum(["pass", "warning", "block"]),
  message: z.string(),
});

export const JobRequestedEventSchema = z.object({
  jobId: z.string().uuid(),
  tenantId: z.string().min(1),
  requesterId: z.string().min(1),
  documentBlobUri: z.string().min(1),
  documentSha256: Sha256HexSchema,
  subtotalAmount: MoneyStrSchema,
  taxAmount: MoneyStrSchema,
  totalAmount: MoneyStrSchema,
});

export const JobApprovalDecidedEventSchema = z.object({
  jobId: z.string().uuid(),
  tenantId: z.string().min(1),
  approverId: z.string().min(1),
  decision: z.enum(["approved", "rejected"]),
  ledgerHash: Sha256HexSchema,
});

export const JobProgressEventSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("step_started"),
    job_id: z.string().uuid(),
    step: z.enum(["parse", "analyze", "await_approval", "commit"]),
    timestamp: z.string().datetime(),
  }),
  z.object({
    type: z.literal("approval_required"),
    job_id: z.string().uuid(),
    reason: z.string(),
    timestamp: z.string().datetime(),
  }),
  z.object({
    type: z.literal("completed"),
    job_id: z.string().uuid(),
    timestamp: z.string().datetime(),
  }),
  z.object({
    type: z.literal("failed"),
    job_id: z.string().uuid(),
    code: z.string(),
    message: z.string(),
    timestamp: z.string().datetime(),
  }),
]);

export type JobStatus = z.infer<typeof JobStatusSchema>;
export type FailureCode = z.infer<typeof FailureCodeSchema>;
export type ErrorCode = z.infer<typeof ErrorCodeSchema>;
export type JobRequestedEvent = z.infer<typeof JobRequestedEventSchema>;
export type JobApprovalDecidedEvent = z.infer<typeof JobApprovalDecidedEventSchema>;
export type JobProgressEvent = z.infer<typeof JobProgressEventSchema>;
