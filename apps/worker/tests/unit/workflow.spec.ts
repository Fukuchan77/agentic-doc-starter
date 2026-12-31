import { createHash } from "node:crypto";
import { InngestTestEngine } from "@inngest/test";
import type { JobRequestedEvent } from "@starter/schemas/workflows";
import type { AgentApiClient } from "@starter/service-clients/agent-api";
import { createInMemoryBlobStore } from "@starter/service-clients/blob-store";
import type { DocServiceClient } from "@starter/service-clients/doc-service";
import { err, ok } from "@starter/service-clients/result";
import { describe, expect, it, vi } from "vitest";
import type { WorkflowDeps } from "../../src/deps.ts";
import { inngest, jobRequestedEvent } from "../../src/inngest.ts";
import { MAX_POLL_ITERATIONS } from "../../src/steps/decision.ts";
import { createDocumentReviewWorkflow } from "../../src/workflow.ts";

const JOB_ID = "00000000-0000-4000-8000-000000000010";
const TENANT_ID = "tenant-wf";
const REQUESTER_ID = "req-wf";
const BLOB_URI = `blob://documents/${TENANT_ID}/${JOB_ID}/document.pdf`;
const DOC_BYTES = new Uint8Array([1, 2, 3, 4]);
const DOC_SHA = createHash("sha256").update(DOC_BYTES).digest("hex");

const BASE_EVENT: JobRequestedEvent = {
  jobId: JOB_ID,
  tenantId: TENANT_ID,
  requesterId: REQUESTER_ID,
  documentBlobUri: BLOB_URI,
  documentSha256: DOC_SHA,
  subtotalAmount: "100000",
  taxAmount: "10000",
  totalAmount: "110000",
};

function makeStatusResponse(status: string, awaitingSince: string | null = null) {
  return {
    job_id: JOB_ID,
    status,
    failure: null,
    requires_hitl: status === "awaiting_approval" ? true : null,
    decision: null,
    awaiting_since: awaitingSince,
    created_at: "2026-01-01T00:00:00.000Z",
    updated_at: "2026-01-01T00:00:00.000Z",
  };
}

async function makeHappyDeps(
  overrides: {
    getLedger?: ReturnType<typeof vi.fn>;
    updateStatus?: ReturnType<typeof vi.fn>;
    commit?: ReturnType<typeof vi.fn>;
    analyze?: ReturnType<typeof vi.fn>;
    parse?: ReturnType<typeof vi.fn>;
    now?: () => Date;
  } = {},
): Promise<{ deps: WorkflowDeps; callOrder: string[] }> {
  const callOrder: string[] = [];
  const blobStore = createInMemoryBlobStore();
  await blobStore.put(BLOB_URI, DOC_BYTES);

  const updateStatus =
    overrides.updateStatus ??
    vi.fn(async (_ctx, _jobId, payload: { status: string }) => {
      callOrder.push(`status:${payload.status}`);
      return ok(
        makeStatusResponse(
          payload.status,
          payload.status === "awaiting_approval" ? "2026-01-01T00:00:00.000Z" : null,
        ),
      );
    });

  const parse =
    overrides.parse ??
    vi.fn(async () => {
      callOrder.push("parse");
      return ok({
        filename: "document.pdf",
        sha256: DOC_SHA,
        chunk_count: 1,
        chunks: [
          {
            node_id: "n1",
            text: "Invoice total 110000",
            evidence: [
              {
                page_number: 1,
                x0: 0.1,
                y0: 0.1,
                x1: 0.5,
                y1: 0.2,
                snippet: "110000",
              },
            ],
          },
        ],
      });
    });

  const analyze =
    overrides.analyze ??
    vi.fn(async () => {
      callOrder.push("analyze");
      return ok({
        job_id: JOB_ID,
        category: "operating_expense",
        subtotal_amount: "100000",
        tax_amount: "10000",
        total_amount: "110000",
        summary: "ok",
        confidence: 0.99,
        evidence_refs: [],
        deterministic_checks: [],
        requires_hitl: true,
      });
    });

  const commit =
    overrides.commit ??
    vi.fn(async () => {
      callOrder.push("commit");
      return ok({
        job_id: JOB_ID,
        created: true,
        committed_at: "2026-01-01T01:00:00.000Z",
      });
    });

  const getLedger =
    overrides.getLedger ??
    vi.fn(async () => {
      callOrder.push("getLedger");
      return ok({
        entries: [],
        integrity: { valid: true, entry_count: 0, first_invalid_index: null },
      });
    });

  return {
    deps: {
      agentApi: {
        updateStatus,
        analyze,
        commit,
        getLedger,
      } as unknown as AgentApiClient,
      docService: { parse } as unknown as DocServiceClient,
      blobStore,
      now: overrides.now ?? (() => new Date("2026-01-01T00:00:00.000Z")),
    },
    callOrder,
  };
}

function makeWaitTransformer(
  handler: (id: string, opts: { timeout: string; if?: string }) => Record<string, unknown> | null,
) {
  const waitCalls: Array<{ id: string; timeout: string; if?: string }> = [];
  const seen = new Map<string, Record<string, unknown> | null>();
  return {
    waitCalls,
    transformCtx: (ctx: unknown) => {
      const typed = ctx as { step: Record<string, unknown> };
      return {
        ...typed,
        step: {
          ...typed.step,
          waitForEvent: async (id: string, opts: { timeout: string; if?: string }) => {
            if (!seen.has(id)) {
              waitCalls.push({ id, timeout: opts.timeout, ...(opts.if ? { if: opts.if } : {}) });
              seen.set(id, handler(id, opts));
            }
            return seen.get(id) ?? null;
          },
        },
      };
    },
  };
}

describe("document-review-workflow", () => {
  it("keeps the function ID and three retries that running jobs depend on", async () => {
    const { deps } = await makeHappyDeps();
    const fn = createDocumentReviewWorkflow(inngest, deps);
    expect(fn.id()).toBe("document-review-workflow");
    expect(fn.opts.retries).toBe(3);
  });

  it("runs steps in order and commits on approved ledger entry", async () => {
    const { deps, callOrder } = await makeHappyDeps({
      getLedger: vi.fn(async () => {
        callOrder.push("getLedger");
        return ok({
          entries: [
            {
              job_id: JOB_ID,
              tenant_id: TENANT_ID,
              requester_id: REQUESTER_ID,
              approver_id: "approver-1",
              decision: "approved",
              recorded_at: "2026-01-01T00:30:00.000Z",
              prev_hash: "0".repeat(64),
              entry_hash: "f".repeat(64),
            },
          ],
          integrity: { valid: true, entry_count: 1, first_invalid_index: null },
        });
      }),
    });

    const wait = makeWaitTransformer(() => ({
      name: "job/approval.decided",
      data: {
        jobId: JOB_ID,
        tenantId: TENANT_ID,
        approverId: "approver-1",
        decision: "approved",
        ledgerHash: "f".repeat(64),
      },
    }));

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(BASE_EVENT)],
      transformCtx: wait.transformCtx as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "completed", jobId: JOB_ID, created: true });
    expect(callOrder).toEqual([
      "status:parsing",
      "parse",
      "status:analyzing",
      "analyze",
      "status:awaiting_approval",
      "getLedger",
      "commit",
    ]);
    expect(wait.waitCalls[0]).toEqual({
      id: "wait-decision-1",
      timeout: "3600s",
      if: "event.data.jobId == async.data.jobId",
    });
  });

  it("marks rejected without calling commit when ledger has rejected entry", async () => {
    const commitSpy = vi.fn();
    const { deps } = await makeHappyDeps({
      commit: commitSpy,
      getLedger: vi.fn(async () =>
        ok({
          entries: [
            {
              job_id: JOB_ID,
              tenant_id: TENANT_ID,
              requester_id: REQUESTER_ID,
              approver_id: "approver-1",
              decision: "rejected",
              recorded_at: "2026-01-01T00:30:00.000Z",
              prev_hash: "0".repeat(64),
              entry_hash: "e".repeat(64),
            },
          ],
          integrity: { valid: true, entry_count: 1, first_invalid_index: null },
        }),
      ),
    });

    const wait = makeWaitTransformer(() => null);
    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(BASE_EVENT)],
      transformCtx: wait.transformCtx as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "rejected", jobId: JOB_ID });
    expect(commitSpy).not.toHaveBeenCalled();
  });

  it("fails with LEDGER_ENTRY_MISSING when event arrives without ledger entry", async () => {
    const commitSpy = vi.fn();
    const { deps } = await makeHappyDeps({ commit: commitSpy });

    const wait = makeWaitTransformer(() => ({
      name: "job/approval.decided",
      data: {
        jobId: JOB_ID,
        tenantId: TENANT_ID,
        approverId: "approver-1",
        decision: "approved",
        ledgerHash: "f".repeat(64),
      },
    }));

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(BASE_EVENT)],
      transformCtx: wait.transformCtx as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toMatchObject({
      status: "failed",
      jobId: JOB_ID,
      failure: { code: "LEDGER_ENTRY_MISSING" },
    });
    expect(commitSpy).not.toHaveBeenCalled();
  });

  // Replaying 168 steps takes about 2 s alone and more than the default 5 s on a busy machine.
  it("expires after 168 null polls without calling commit", async () => {
    const commitSpy = vi.fn();
    const { deps } = await makeHappyDeps({ commit: commitSpy });

    const wait = makeWaitTransformer(() => null);
    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(BASE_EVENT)],
      transformCtx: wait.transformCtx as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "expired", jobId: JOB_ID });
    expect(wait.waitCalls).toHaveLength(MAX_POLL_ITERATIONS);
    expect(wait.waitCalls[0]?.id).toBe("wait-decision-1");
    expect(wait.waitCalls[MAX_POLL_ITERATIONS - 1]?.id).toBe(
      `wait-decision-${MAX_POLL_ITERATIONS}`,
    );
    expect(commitSpy).not.toHaveBeenCalled();
  }, 30_000);

  it("rechecks ledger and commits when mark-expired returns 409 conflict", async () => {
    let ledgerCalls = 0;
    const { deps } = await makeHappyDeps({
      now: () => new Date("2026-01-08T00:00:00.000Z"),
      updateStatus: vi.fn(async (_ctx, _jobId, payload: { status: string }) => {
        if (payload.status === "expired") {
          return err({
            status: 409,
            code: "ALREADY_DECIDED",
            message: "already decided",
            retriable: false,
          });
        }
        return ok(
          makeStatusResponse(
            payload.status,
            payload.status === "awaiting_approval" ? "2026-01-01T00:00:00.000Z" : null,
          ),
        );
      }),
      getLedger: vi.fn(async () => {
        ledgerCalls += 1;
        return ok({
          entries: [
            {
              job_id: JOB_ID,
              tenant_id: TENANT_ID,
              requester_id: REQUESTER_ID,
              approver_id: "approver-1",
              decision: "approved",
              recorded_at: "2026-01-07T23:59:59.000Z",
              prev_hash: "0".repeat(64),
              entry_hash: "d".repeat(64),
            },
          ],
          integrity: { valid: true, entry_count: 1, first_invalid_index: null },
        });
      }),
    });

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(BASE_EVENT)],
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "completed", jobId: JOB_ID, created: true });
    expect(ledgerCalls).toBe(1);
  });

  it("terminates with mark-failed on business failure without running analyze", async () => {
    const analyzeSpy = vi.fn();
    const { deps } = await makeHappyDeps({ analyze: analyzeSpy });

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create({ ...BASE_EVENT, documentSha256: "0".repeat(64) })],
    });

    const { result } = await engine.execute();
    expect(result).toMatchObject({
      status: "failed",
      jobId: JOB_ID,
      failure: { code: "DOCUMENT_HASH_MISMATCH" },
    });
    expect(analyzeSpy).not.toHaveBeenCalled();
  });

  it("catches thrown step error and records STEP_RETRIES_EXHAUSTED with stepId", async () => {
    const { deps } = await makeHappyDeps({
      analyze: vi.fn().mockResolvedValue(
        err({
          status: 503,
          code: "HTTP_503",
          message: "service unavailable",
          retriable: true,
        }),
      ),
    });

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(BASE_EVENT)],
      transformCtx: ((ctx: unknown) => {
        const typed = ctx as { step: { run: <T>(id: string, fn: () => Promise<T>) => Promise<T> } };
        return {
          ...typed,
          step: {
            ...typed.step,
            run: async <T>(_id: string, stepFn: () => Promise<T>) => stepFn(),
          },
        };
      }) as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toMatchObject({
      status: "failed",
      jobId: JOB_ID,
      failure: { code: "STEP_RETRIES_EXHAUSTED" },
    });
    if (result && typeof result === "object" && "failure" in result) {
      expect((result as { failure: { message: string } }).failure.message).toContain(
        "analyze-document",
      );
    }
  });
});

describe("a second run for the same job", () => {
  it("skips new runs while one is active for the job", async () => {
    const { deps } = await makeHappyDeps();
    const fn = createDocumentReviewWorkflow(inngest, deps);
    expect(fn.opts.singleton).toEqual({
      key: 'event.data.tenantId + "/" + event.data.jobId',
      mode: "skip",
    });
  });

  it("ends without touching a job that has already moved past parsing", async () => {
    const updateStatus = vi.fn(async () =>
      err({
        status: 409,
        code: "INVALID_STATUS_TRANSITION",
        message: "Cannot transition job from 'awaiting_approval' to 'parsing'.",
        retriable: false,
      }),
    );
    const { deps, callOrder } = await makeHappyDeps({ updateStatus });
    const engine = new InngestTestEngine({
      function: createDocumentReviewWorkflow(inngest, deps),
      events: [jobRequestedEvent.create(BASE_EVENT)],
    });

    const { result, error } = await engine.execute();

    expect(error).toBeUndefined();
    expect(result).toEqual({ status: "skipped", jobId: JOB_ID });
    expect(updateStatus).toHaveBeenCalledTimes(1);
    expect(callOrder).toEqual([]);
  });
});
