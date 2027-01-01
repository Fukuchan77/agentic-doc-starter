import type { JobRequestedEvent } from "@starter/schemas/workflows";
import type { AgentApiClient } from "@starter/service-clients/agent-api";
import { createInMemoryBlobStore } from "@starter/service-clients/blob-store";
import type { DocServiceClient } from "@starter/service-clients/doc-service";
import { err, ok } from "@starter/service-clients/result";
import { describe, expect, it, vi } from "vitest";
import { createWorkflowDeps, type WorkflowDeps } from "../../src/deps.ts";
import { analyzeStep } from "../../src/steps/analyze.ts";
import { commitStep } from "../../src/steps/commit.ts";
import {
  buildRetriesExhaustedFailure,
  MAX_FAILURE_MESSAGE_LENGTH,
  markExpiredStep,
  truncateFailureMessage,
  updateStatusStep,
} from "../../src/steps/status.ts";

const EVENT: JobRequestedEvent = {
  jobId: "00000000-0000-4000-8000-000000000002",
  tenantId: "tenant-steps",
  requesterId: "req-user-1",
  documentBlobUri:
    "blob://documents/tenant-steps/00000000-0000-4000-8000-000000000002/document.pdf",
  documentSha256: "a".repeat(64),
  subtotalAmount: "100000",
  taxAmount: "10000",
  totalAmount: "110000",
};

const EVIDENCE = [
  {
    page_number: 1,
    x0: 0.1,
    y0: 0.1,
    x1: 0.4,
    y1: 0.2,
    snippet: "Total 110000",
  },
];

function makeDeps(agentApi: Partial<AgentApiClient>): WorkflowDeps {
  return {
    agentApi: agentApi as AgentApiClient,
    docService: {} as DocServiceClient,
    blobStore: createInMemoryBlobStore(),
    now: () => new Date("2026-01-01T00:00:00.000Z"),
  };
}

describe("analyzeStep", () => {
  it("propagates workflow CallerContext and declared amount strings verbatim", async () => {
    const analyzeSpy = vi.fn().mockResolvedValue(
      ok({
        job_id: EVENT.jobId,
        category: "operating_expense",
        subtotal_amount: "100000",
        tax_amount: "10000",
        total_amount: "110000",
        summary: "ok",
        confidence: 0.9,
        evidence_refs: EVIDENCE,
        deterministic_checks: [],
        requires_hitl: true,
      }),
    );
    const deps = makeDeps({ analyze: analyzeSpy });

    const outcome = await analyzeStep(deps, EVENT, {
      documentText: "Invoice body",
      evidenceRefs: EVIDENCE,
    });

    expect(outcome.ok).toBe(true);
    expect(analyzeSpy).toHaveBeenCalledWith(
      {
        tenantId: EVENT.tenantId,
        actorId: EVENT.requesterId,
        roles: ["workflow"],
      },
      {
        job_id: EVENT.jobId,
        tenant_id: EVENT.tenantId,
        document_text: "Invoice body",
        evidence_refs: EVIDENCE,
        subtotal_amount: "100000",
        tax_amount: "10000",
        total_amount: "110000",
      },
    );
  });

  it("returns ANALYSIS_REJECTED on 422 non-retriable error", async () => {
    const deps = makeDeps({
      analyze: vi.fn().mockResolvedValue(
        err({
          status: 422,
          code: "VALIDATION_FAILED",
          message: "invalid input",
          retriable: false,
        }),
      ),
    });

    const outcome = await analyzeStep(deps, EVENT, {
      documentText: "Invoice",
      evidenceRefs: EVIDENCE,
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("ANALYSIS_REJECTED");
    }
  });

  it("throws on retriable 5xx error", async () => {
    const deps = makeDeps({
      analyze: vi.fn().mockResolvedValue(
        err({
          status: 500,
          code: "INTERNAL_ERROR",
          message: "boom",
          retriable: true,
        }),
      ),
    });

    await expect(
      analyzeStep(deps, EVENT, {
        documentText: "Invoice",
        evidenceRefs: EVIDENCE,
      }),
    ).rejects.toThrow("boom");
  });
});

describe("commitStep", () => {
  it("preserves created flag from Agent API response", async () => {
    const deps = makeDeps({
      commit: vi.fn().mockResolvedValue(
        ok({
          job_id: EVENT.jobId,
          created: false,
          committed_at: "2026-01-02T00:00:00.000Z",
        }),
      ),
    });

    const result = await commitStep(deps, EVENT);
    expect(result.created).toBe(false);
    expect(result.committedAt).toBe("2026-01-02T00:00:00.000Z");
  });

  it("throws when commit returns an error", async () => {
    const deps = makeDeps({
      commit: vi.fn().mockResolvedValue(
        err({
          status: 500,
          code: "INTERNAL_ERROR",
          message: "commit failed",
          retriable: true,
        }),
      ),
    });

    await expect(commitStep(deps, EVENT)).rejects.toThrow("commit failed");
  });
});

describe("status helpers", () => {
  it("truncates failure messages to 500 chars", async () => {
    const longMessage = "x".repeat(750);
    expect(truncateFailureMessage(longMessage)).toHaveLength(MAX_FAILURE_MESSAGE_LENGTH);

    const updateSpy = vi.fn().mockResolvedValue(
      ok({
        job_id: EVENT.jobId,
        status: "failed",
        failure: { code: "DOCUMENT_PARSE_FAILED", message: longMessage.slice(0, 500) },
        requires_hitl: null,
        decision: null,
        awaiting_since: null,
        created_at: "2026-01-01T00:00:00.000Z",
        updated_at: "2026-01-01T00:00:00.000Z",
      }),
    );
    const deps = makeDeps({ updateStatus: updateSpy });

    await updateStatusStep(deps, EVENT, "failed", {
      code: "DOCUMENT_PARSE_FAILED",
      message: longMessage,
    });

    expect(updateSpy).toHaveBeenCalledWith(
      expect.anything(),
      EVENT.jobId,
      expect.objectContaining({
        status: "failed",
        failure: {
          code: "DOCUMENT_PARSE_FAILED",
          message: "x".repeat(500),
        },
      }),
    );
  });

  it("throws when updateStatus returns an error", async () => {
    const deps = makeDeps({
      updateStatus: vi.fn().mockResolvedValue(
        err({
          status: 500,
          code: "INTERNAL_ERROR",
          message: "status update failed",
          retriable: true,
        }),
      ),
    });

    await expect(updateStatusStep(deps, EVENT, "parsing")).rejects.toThrow("status update failed");
  });

  it("builds STEP_RETRIES_EXHAUSTED failure including stepId", () => {
    const failure = buildRetriesExhaustedFailure("analyze-document", new Error("upstream 502"));
    expect(failure.code).toBe("STEP_RETRIES_EXHAUSTED");
    expect(failure.message).toContain("analyze-document");
    expect(failure.message).toContain("upstream 502");
  });

  it("handles non-Error values in buildRetriesExhaustedFailure", () => {
    const failure = buildRetriesExhaustedFailure("parse-document", "raw string error");
    expect(failure.code).toBe("STEP_RETRIES_EXHAUSTED");
    expect(failure.message).toContain("parse-document");
    expect(failure.message).toContain("raw string error");
  });

  it("returns conflict:true when markExpiredStep receives 409", async () => {
    const deps = makeDeps({
      updateStatus: vi.fn().mockResolvedValue(
        err({
          status: 409,
          code: "ALREADY_DECIDED",
          message: "already decided",
          retriable: false,
        }),
      ),
    });

    const result = await markExpiredStep(deps, EVENT);
    expect(result).toEqual({ expired: false, conflict: true });
  });

  it("returns expired:true on success and throws on non-409 error", async () => {
    const okDeps = makeDeps({
      updateStatus: vi.fn().mockResolvedValue(
        ok({
          job_id: EVENT.jobId,
          status: "expired",
          failure: null,
          requires_hitl: true,
          decision: null,
          awaiting_since: "2026-01-01T00:00:00.000Z",
          created_at: "2026-01-01T00:00:00.000Z",
          updated_at: "2026-01-08T00:00:00.000Z",
        }),
      ),
    });
    const okResult = await markExpiredStep(okDeps, EVENT);
    expect(okResult.expired).toBe(true);

    const errDeps = makeDeps({
      updateStatus: vi.fn().mockResolvedValue(
        err({
          status: 500,
          code: "INTERNAL_ERROR",
          message: "db down",
          retriable: true,
        }),
      ),
    });
    await expect(markExpiredStep(errDeps, EVENT)).rejects.toThrow("db down");
  });
});

describe("createWorkflowDeps", () => {
  it("builds runtime dependencies from validated env", () => {
    const deps = createWorkflowDeps({
      AGENT_API_BASE_URL: "http://127.0.0.1:8000",
      DOC_SERVICE_BASE_URL: "http://127.0.0.1:8001",
      AZURE_STORAGE_CONNECTION_STRING:
        "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;",
      BLOB_CONTAINER: "documents",
      INNGEST_BASE_URL: "http://127.0.0.1:8288",
      INNGEST_DEV: "1",
      APP_ENV: "local",
    });

    expect(typeof deps.agentApi.analyze).toBe("function");
    expect(typeof deps.docService.parse).toBe("function");
    expect(typeof deps.blobStore.get).toBe("function");
    expect(deps.now()).toBeInstanceOf(Date);
  });
});
