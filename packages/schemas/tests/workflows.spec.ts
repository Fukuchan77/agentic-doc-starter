import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  ErrorCodeSchema,
  FailureCodeSchema,
  JOB_APPROVAL_DECIDED_EVENT,
  JOB_REQUESTED_EVENT,
  JobApprovalDecidedEventSchema,
  JobProgressEventSchema,
  JobRequestedEventSchema,
  JobStatusSchema,
  MoneyStrSchema,
} from "../src/workflows.ts";

const VALID_UUID = "11111111-1111-4111-8111-111111111111";
const VALID_HASH = "a".repeat(64);
const VALID_TS = "2026-01-01T00:00:00Z";

describe("workflow contracts", () => {
  it("exports canonical event name constants", () => {
    expect(JOB_REQUESTED_EVENT).toBe("job/requested");
    expect(JOB_APPROVAL_DECIDED_EVENT).toBe("job/approval.decided");
  });

  it("validates JobRequestedEventSchema with decimal string amounts", () => {
    const base = {
      jobId: VALID_UUID,
      tenantId: "tenant-a",
      requesterId: "user-1",
      documentBlobUri: `blob://documents/tenant-a/${VALID_UUID}/document.pdf`,
      documentSha256: VALID_HASH,
      subtotalAmount: "100000.50",
      taxAmount: "10000",
      totalAmount: "110000.50",
    };
    expect(JobRequestedEventSchema.safeParse(base).success).toBe(true);
    expect(MoneyStrSchema.safeParse("100000.50").success).toBe(true);

    for (const bad of [100000, "1e3", "1,000"]) {
      expect(JobRequestedEventSchema.safeParse({ ...base, subtotalAmount: bad }).success).toBe(
        false,
      );
      expect(JobRequestedEventSchema.safeParse({ ...base, taxAmount: bad }).success).toBe(false);
      expect(JobRequestedEventSchema.safeParse({ ...base, totalAmount: bad }).success).toBe(false);
    }

    const { totalAmount: _missing, ...withoutTotal } = base;
    expect(JobRequestedEventSchema.safeParse(withoutTotal).success).toBe(false);

    expect(
      JobRequestedEventSchema.safeParse({ ...base, documentSha256: "not-a-sha256" }).success,
    ).toBe(false);
  });

  it("excludes approvalToken from JobApprovalDecidedEventSchema and validates ledgerHash", () => {
    const shapeKeys = Object.keys(JobApprovalDecidedEventSchema.shape).sort();
    expect(shapeKeys).toEqual(["approverId", "decision", "jobId", "ledgerHash", "tenantId"]);

    const parsed = JobApprovalDecidedEventSchema.safeParse({
      jobId: VALID_UUID,
      tenantId: "tenant-a",
      approverId: "approver-1",
      decision: "approved",
      ledgerHash: VALID_HASH,
      approvalToken: "tok_should_not_appear_1234",
    });
    if (parsed.success) {
      expect("approvalToken" in parsed.data).toBe(false);
      expect(Object.keys(parsed.data).sort()).toEqual([
        "approverId",
        "decision",
        "jobId",
        "ledgerHash",
        "tenantId",
      ]);
    }

    expect(
      JobApprovalDecidedEventSchema.safeParse({
        jobId: VALID_UUID,
        tenantId: "tenant-a",
        approverId: "approver-1",
        decision: "approved",
        ledgerHash: "short-hash",
      }).success,
    ).toBe(false);
  });

  it("uses snake_case keys and all 4 event types in JobProgressEventSchema", () => {
    const events = [
      { type: "step_started", job_id: VALID_UUID, step: "parse", timestamp: VALID_TS },
      { type: "approval_required", job_id: VALID_UUID, reason: "hitl", timestamp: VALID_TS },
      { type: "completed", job_id: VALID_UUID, timestamp: VALID_TS },
      {
        type: "failed",
        job_id: VALID_UUID,
        code: "DOCUMENT_PARSE_FAILED",
        message: "Parse failed",
        timestamp: VALID_TS,
      },
    ];
    for (const ev of events) {
      expect(JobProgressEventSchema.safeParse(ev).success).toBe(true);
    }

    // camelCase jobId must be rejected
    expect(
      JobProgressEventSchema.safeParse({
        type: "completed",
        jobId: VALID_UUID,
        timestamp: VALID_TS,
      }).success,
    ).toBe(false);
  });

  it("defines exact enum sets for JobStatus, FailureCode, and ErrorCode", () => {
    expect(JobStatusSchema.options).toEqual([
      "queued",
      "parsing",
      "analyzing",
      "awaiting_approval",
      "completed",
      "rejected",
      "expired",
      "failed",
    ]);

    expect(FailureCodeSchema.options).toEqual([
      "DOCUMENT_HASH_MISMATCH",
      "EVIDENCE_UNAVAILABLE",
      "DOCUMENT_TEXT_TOO_LONG",
      "DOCUMENT_PARSE_FAILED",
      "DOCUMENT_UNAVAILABLE",
      "ANALYSIS_REJECTED",
      "LEDGER_ENTRY_MISSING",
      "STEP_RETRIES_EXHAUSTED",
    ]);

    expect(ErrorCodeSchema.options).toEqual([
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
    expect(ErrorCodeSchema.options).toHaveLength(18);
  });

  it("stays independent of Inngest and Temporal imports", () => {
    const src = readFileSync(resolve(import.meta.dirname, "../src/workflows.ts"), "utf-8");
    expect(src).not.toMatch(/from\s+["']inngest/);
    expect(src).not.toMatch(/import\s+["']inngest/);
    expect(src).not.toMatch(/from\s+["']@temporalio|import\s+["']@temporalio|temporal/);
  });
});
