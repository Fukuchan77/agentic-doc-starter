import { z } from "zod";

/**
 * Engine-independent workflow & HITL contracts (leaf package discipline).
 * Neither Inngest nor Temporal APIs may be imported here.
 */

export const MoneyStrSchema = z
  .string()
  .regex(/^-?\d+(\.\d+)?$/, "Monetary amounts must be serialized decimal strings");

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
  documentSha256: z.string().regex(/^[a-f0-9]{64}$/),
});

export const JobApprovalDecidedEventSchema = z.object({
  jobId: z.string().uuid(),
  tenantId: z.string().min(1),
  approverId: z.string().min(1),
  decision: z.enum(["approved", "rejected"]),
  approvalToken: z.string().min(16),
  comment: z.string().max(1000).optional(),
});

export const JobProgressEventSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("step_started"),
    jobId: z.string().uuid(),
    step: z.enum(["parse", "analyze", "await_approval", "commit"]),
    timestamp: z.string().datetime(),
  }),
  z.object({
    type: z.literal("approval_required"),
    jobId: z.string().uuid(),
    reason: z.string(),
    timestamp: z.string().datetime(),
  }),
  z.object({
    type: z.literal("completed"),
    jobId: z.string().uuid(),
    timestamp: z.string().datetime(),
  }),
  z.object({
    type: z.literal("failed"),
    jobId: z.string().uuid(),
    code: z.string(),
    message: z.string(),
    timestamp: z.string().datetime(),
  }),
]);

export type JobRequestedEvent = z.infer<typeof JobRequestedEventSchema>;
export type JobApprovalDecidedEvent = z.infer<typeof JobApprovalDecidedEventSchema>;
export type JobProgressEvent = z.infer<typeof JobProgressEventSchema>;
