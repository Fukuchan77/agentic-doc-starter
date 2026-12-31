import type { components } from "@starter/schemas/generated/api-service";
import { z } from "zod";

const MONEY_STRING_PATTERN = /^-?\d+(\.\d+)?$/;

export const MoneyStringSchema = z.string().regex(MONEY_STRING_PATTERN, {
  message: "Expected decimal string without exponent or separators",
});

export const JobStatusSchema = z.enum([
  "queued",
  "parsing",
  "analyzing",
  "awaiting_approval",
  "completed",
  "rejected",
  "expired",
  "failed",
]) satisfies z.ZodType<components["schemas"]["JobStatus"]>;

export const FailureCodeSchema = z.enum([
  "DOCUMENT_HASH_MISMATCH",
  "EVIDENCE_UNAVAILABLE",
  "DOCUMENT_TEXT_TOO_LONG",
  "DOCUMENT_PARSE_FAILED",
  "DOCUMENT_UNAVAILABLE",
  "ANALYSIS_REJECTED",
  "LEDGER_ENTRY_MISSING",
  "STEP_RETRIES_EXHAUSTED",
]) satisfies z.ZodType<components["schemas"]["FailureCode"]>;

export const JobFailureSchema = z.object({
  code: FailureCodeSchema,
  message: z.string(),
}) satisfies z.ZodType<components["schemas"]["JobFailure"]>;

export const JobDecisionViewSchema = z.object({
  approver_id: z.string(),
  decision: z.enum(["approved", "rejected"]),
  recorded_at: z.string(),
}) satisfies z.ZodType<components["schemas"]["JobDecisionView"]>;

export const EvidenceBoundingBoxSchema = z.object({
  page_number: z.number().int().min(1),
  x0: z.number().min(0).max(1),
  y0: z.number().min(0).max(1),
  x1: z.number().min(0).max(1),
  y1: z.number().min(0).max(1),
  snippet: z.string(),
}) satisfies z.ZodType<components["schemas"]["EvidenceBoundingBox"]>;

export const DeterministicCheckSchema = z.object({
  rule_code: z.string(),
  status: z.enum(["pass", "warning", "block"]),
  message: z.string(),
}) satisfies z.ZodType<components["schemas"]["DeterministicCheck"]>;

export const DocumentProposalSchema = z.object({
  job_id: z.string(),
  category: z.enum(["capital_expense", "operating_expense", "manual_review"]),
  subtotal_amount: MoneyStringSchema,
  tax_amount: MoneyStringSchema,
  total_amount: MoneyStringSchema,
  summary: z.string(),
  confidence: z.number().min(0).max(1),
  evidence_refs: z.array(EvidenceBoundingBoxSchema),
  deterministic_checks: z.array(DeterministicCheckSchema),
  requires_hitl: z.boolean(),
}) satisfies z.ZodType<components["schemas"]["DocumentProposal"]>;

export const RegisterJobResponseSchema = z.object({
  job_id: z.string(),
  created: z.boolean(),
  dispatched: z.boolean(),
}) satisfies z.ZodType<components["schemas"]["RegisterJobResponse"]>;

export const JobStatusResponseSchema = z.object({
  job_id: z.string(),
  status: JobStatusSchema,
  failure: JobFailureSchema.nullable(),
  requires_hitl: z.boolean().nullable(),
  decision: JobDecisionViewSchema.nullable(),
  awaiting_since: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
}) satisfies z.ZodType<components["schemas"]["JobStatusResponse"]>;

export const CommitResponseSchema = z.object({
  job_id: z.string(),
  created: z.boolean(),
  committed_at: z.string(),
}) satisfies z.ZodType<components["schemas"]["CommitResponse"]>;

export const ApprovalDecisionResponseSchema = z.object({
  job_id: z.string(),
  decision: z.enum(["approved", "rejected"]),
  ledger_hash: z.string(),
  recorded_at: z.string(),
}) satisfies z.ZodType<components["schemas"]["ApprovalDecisionResponse"]>;

export const PendingApprovalSchema = z.object({
  job_id: z.string(),
  requester_id: z.string(),
  proposal: DocumentProposalSchema,
  approval_token: z.string(),
  awaiting_since: z.string(),
  is_own_job: z.boolean(),
}) satisfies z.ZodType<components["schemas"]["PendingApproval"]>;

export const PendingApprovalsResponseSchema = z.array(PendingApprovalSchema);

export const LedgerEntryViewSchema = z.object({
  job_id: z.string(),
  tenant_id: z.string(),
  requester_id: z.string(),
  approver_id: z.string(),
  decision: z.enum(["approved", "rejected"]),
  recorded_at: z.string(),
  prev_hash: z.string(),
  entry_hash: z.string(),
}) satisfies z.ZodType<components["schemas"]["LedgerEntryView"]>;

export const IntegrityReportSchema = z.object({
  valid: z.boolean(),
  entry_count: z.number().int().min(0),
  first_invalid_index: z.number().int().min(0).nullable(),
}) satisfies z.ZodType<components["schemas"]["IntegrityReport"]>;

export const JobLedgerResponseSchema = z.object({
  entries: z.array(LedgerEntryViewSchema),
  integrity: IntegrityReportSchema,
}) satisfies z.ZodType<components["schemas"]["JobLedgerResponse"]>;

export const ParsedChunkSchema = z.object({
  node_id: z.string(),
  text: z.string(),
  evidence: z.array(EvidenceBoundingBoxSchema),
});

export const ParseDocumentResponseSchema = z.object({
  filename: z.string(),
  sha256: z.string(),
  chunk_count: z.number().int().min(0),
  chunks: z.array(ParsedChunkSchema),
});

export type RegisterJobResponse = z.infer<typeof RegisterJobResponseSchema>;
export type JobStatusResponse = z.infer<typeof JobStatusResponseSchema>;
export type CommitResponse = z.infer<typeof CommitResponseSchema>;
export type DocumentProposal = z.infer<typeof DocumentProposalSchema>;
export type ApprovalDecisionResponse = z.infer<typeof ApprovalDecisionResponseSchema>;
export type PendingApproval = z.infer<typeof PendingApprovalSchema>;
export type JobLedgerResponse = z.infer<typeof JobLedgerResponseSchema>;
export type ParseDocumentResponse = z.infer<typeof ParseDocumentResponseSchema>;
