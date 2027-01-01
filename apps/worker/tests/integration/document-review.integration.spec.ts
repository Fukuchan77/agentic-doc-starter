import { createHash, randomUUID } from "node:crypto";
import { InngestTestEngine } from "@inngest/test";
import type { JobRequestedEvent } from "@starter/schemas/workflows";
import { documentBlobUri } from "@starter/service-clients/blob-uri";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { WorkflowDeps } from "../../src/deps.ts";
import { inngest, jobRequestedEvent } from "../../src/inngest.ts";
import { createDocumentReviewWorkflow } from "../../src/workflow.ts";
import { makePdf } from "./fixtures/make-pdf.ts";
import {
  createTestDeps,
  justAfterApprovalDeadline,
  type StartedServices,
  startServices,
} from "./harness.ts";

let services: StartedServices;
const usedTenants = new Set<string>();

beforeAll(async () => {
  services = await startServices();
});

afterAll(async () => {
  await services.stopServices();
});

async function registerJobForTest(
  deps: WorkflowDeps,
  options: {
    pdfBytes: Uint8Array;
    subtotalAmount: string;
    taxAmount: string;
    totalAmount: string;
  },
): Promise<JobRequestedEvent> {
  const jobId = randomUUID();
  const tenantId = `tenant-it-${randomUUID()}`;
  const requesterId = "requester-1";
  // A shared tenant would let one test see another test's pending approvals.
  expect(usedTenants.has(tenantId)).toBe(false);
  usedTenants.add(tenantId);
  const blobUri = documentBlobUri(tenantId, jobId, ".pdf");
  const sha256 = createHash("sha256").update(options.pdfBytes).digest("hex");

  await deps.blobStore.put(blobUri, options.pdfBytes);
  const reg = await deps.agentApi.registerJob(
    { tenantId, actorId: requesterId, roles: ["requester"] },
    {
      job_id: jobId,
      tenant_id: tenantId,
      document_blob_uri: blobUri,
      document_sha256: sha256,
      subtotal_amount: options.subtotalAmount,
      tax_amount: options.taxAmount,
      total_amount: options.totalAmount,
    },
    `idem-${jobId}`,
  );
  expect(reg.ok).toBe(true);

  return {
    jobId,
    tenantId,
    requesterId,
    documentBlobUri: blobUri,
    documentSha256: sha256,
    subtotalAmount: options.subtotalAmount,
    taxAmount: options.taxAmount,
    totalAmount: options.totalAmount,
  };
}

function makeWaitTransformer(
  handler: (id: string) => Promise<Record<string, unknown> | null>,
): NonNullable<InngestTestEngine.Options["transformCtx"]> {
  const seen = new Map<string, Record<string, unknown> | null>();
  return (ctx) => ({
    ...ctx,
    step: {
      ...ctx.step,
      waitForEvent: (async (id: string) => {
        if (!seen.has(id)) {
          seen.set(id, await handler(id));
        }
        return seen.get(id) ?? null;
      }) as typeof ctx.step.waitForEvent,
    },
  });
}

async function ledgerOf(deps: WorkflowDeps, event: JobRequestedEvent) {
  const ledger = await deps.agentApi.getLedger(
    { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
    event.jobId,
  );
  if (!ledger.ok) {
    throw new Error(`ledger lookup failed: ${ledger.error.code}`);
  }
  return ledger.value;
}

async function statusOf(deps: WorkflowDeps, event: JobRequestedEvent): Promise<string> {
  const job = await deps.agentApi.getJob(
    { tenantId: event.tenantId, actorId: event.requesterId, roles: ["requester"] },
    event.jobId,
  );
  if (!job.ok) {
    throw new Error(`status lookup failed: ${job.error.code}`);
  }
  return job.value.status;
}

describe("document review integration scenarios (a)-(f)", () => {
  it("(a) low-amount submission still enters awaiting_approval with empty ledger before decision", async () => {
    let now = new Date();
    const deps = createTestDeps({
      agentApiUrl: services.agentApiUrl,
      docServiceUrl: services.docServiceUrl,
      now: () => now,
    });
    const event = await registerJobForTest(deps, {
      pdfBytes: makePdf({ pages: 1, text: "Receipt total 9999" }),
      subtotalAmount: "9090",
      taxAmount: "909",
      totalAmount: "9999",
    });

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(event)],
      transformCtx: makeWaitTransformer(async (id) => {
        if (id === "wait-decision-1") {
          const ledger = await deps.agentApi.getLedger(
            { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
            event.jobId,
          );
          expect(ledger.ok).toBe(true);
          if (ledger.ok) {
            expect(ledger.value.entries).toHaveLength(0);
          }
          now = justAfterApprovalDeadline();
        }
        return null;
      }) as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "expired", jobId: event.jobId });
  });

  it("(b)(e)(f) approves via HTTP after SoD rejection, verifies ledger integrity, rejects token replay", async () => {
    const deps = createTestDeps({
      agentApiUrl: services.agentApiUrl,
      docServiceUrl: services.docServiceUrl,
    });
    const event = await registerJobForTest(deps, {
      pdfBytes: makePdf({ pages: 1, text: "Invoice total 110000" }),
      subtotalAmount: "100000",
      taxAmount: "10000",
      totalAmount: "110000",
    });

    let approvalToken = "";
    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(event)],
      transformCtx: makeWaitTransformer(async () => {
        const pending = await deps.agentApi.listPending({
          tenantId: event.tenantId,
          actorId: "approver-1",
          roles: ["approver"],
        });
        expect(pending.ok).toBe(true);
        if (!pending.ok || !pending.value[0]) {
          throw new Error("expected pending approval");
        }
        approvalToken = pending.value[0].approval_token;

        // (e) Self-approval must fail with 403 SEPARATION_OF_DUTIES_VIOLATION.
        const selfApprove = await deps.agentApi.decide(
          { tenantId: event.tenantId, actorId: event.requesterId, roles: ["approver"] },
          {
            job_id: event.jobId,
            tenant_id: event.tenantId,
            decision: "approved",
            approval_token: approvalToken,
          },
        );
        expect(selfApprove.ok).toBe(false);
        if (!selfApprove.ok) {
          expect(selfApprove.error.status).toBe(403);
          expect(selfApprove.error.code).toBe("SEPARATION_OF_DUTIES_VIOLATION");
        }
        expect((await ledgerOf(deps, event)).entries).toHaveLength(0);

        // Different approver succeeds with the same token.
        const decided = await deps.agentApi.decide(
          { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
          {
            job_id: event.jobId,
            tenant_id: event.tenantId,
            decision: "approved",
            approval_token: approvalToken,
          },
        );
        expect(decided.ok).toBe(true);
        if (!decided.ok) {
          throw new Error("expected approval success");
        }

        return {
          name: "job/approval.decided",
          data: {
            jobId: event.jobId,
            tenantId: event.tenantId,
            approverId: "approver-1",
            decision: "approved",
            ledgerHash: decided.value.ledger_hash,
          },
        };
      }) as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "completed", jobId: event.jobId, created: true });

    const ledger = await deps.agentApi.getLedger(
      { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
      event.jobId,
    );
    expect(ledger.ok).toBe(true);
    if (ledger.ok) {
      expect(ledger.value.entries).toHaveLength(1);
      expect(ledger.value.integrity.valid).toBe(true);
      expect(ledger.value.integrity.entry_count).toBeGreaterThanOrEqual(1);
      expect(ledger.value.integrity.first_invalid_index).toBeNull();
    }

    // (f) Replaying the consumed token returns 409 APPROVAL_TOKEN_REPLAYED.
    const replay = await deps.agentApi.decide(
      { tenantId: event.tenantId, actorId: "approver-2", roles: ["approver"] },
      {
        job_id: event.jobId,
        tenant_id: event.tenantId,
        decision: "approved",
        approval_token: approvalToken,
      },
    );
    expect(replay.ok).toBe(false);
    if (!replay.ok) {
      expect(replay.error.status).toBe(409);
      expect(replay.error.code).toBe("APPROVAL_TOKEN_REPLAYED");
    }
    expect((await ledgerOf(deps, event)).entries).toHaveLength(1);

    // Idempotent second commit returns created=false.
    const secondCommit = await deps.agentApi.commit(
      { tenantId: event.tenantId, actorId: event.requesterId, roles: ["workflow"] },
      event.jobId,
    );
    expect(secondCommit.ok).toBe(true);
    if (secondCommit.ok) {
      expect(secondCommit.value.created).toBe(false);
    }
  });

  it("(c) rejects without committing and records 1 ledger entry", async () => {
    const deps = createTestDeps({
      agentApiUrl: services.agentApiUrl,
      docServiceUrl: services.docServiceUrl,
    });
    const event = await registerJobForTest(deps, {
      pdfBytes: makePdf({ pages: 1, text: "Invoice total 110000" }),
      subtotalAmount: "100000",
      taxAmount: "10000",
      totalAmount: "110000",
    });

    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(event)],
      transformCtx: makeWaitTransformer(async () => {
        const pending = await deps.agentApi.listPending({
          tenantId: event.tenantId,
          actorId: "approver-1",
          roles: ["approver"],
        });
        expect(pending.ok).toBe(true);
        if (!pending.ok || !pending.value[0]) {
          throw new Error("expected pending approval");
        }
        const decided = await deps.agentApi.decide(
          { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
          {
            job_id: event.jobId,
            tenant_id: event.tenantId,
            decision: "rejected",
            approval_token: pending.value[0].approval_token,
          },
        );
        expect(decided.ok).toBe(true);
        return null;
      }) as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "rejected", jobId: event.jobId });
    expect((await ledgerOf(deps, event)).entries.map((entry) => entry.decision)).toEqual([
      "rejected",
    ]);
    expect(await statusOf(deps, event)).toBe("rejected");
  });

  it("(d) expires after 7 days and rejects subsequent decide with 409 JOB_NOT_AWAITING_APPROVAL", async () => {
    let now = new Date();
    const deps = createTestDeps({
      agentApiUrl: services.agentApiUrl,
      docServiceUrl: services.docServiceUrl,
      now: () => now,
    });
    const event = await registerJobForTest(deps, {
      pdfBytes: makePdf({ pages: 1, text: "Invoice total 110000" }),
      subtotalAmount: "100000",
      taxAmount: "10000",
      totalAmount: "110000",
    });

    let approvalToken = "";
    const waits: string[] = [];
    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(event)],
      transformCtx: makeWaitTransformer(async (id) => {
        waits.push(id);
        const pending = await deps.agentApi.listPending({
          tenantId: event.tenantId,
          actorId: "approver-1",
          roles: ["approver"],
        });
        if (pending.ok && pending.value[0]) {
          approvalToken = pending.value[0].approval_token;
        }
        now = justAfterApprovalDeadline();
        return null;
      }) as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "expired", jobId: event.jobId });

    // The clock moved exactly 7 days, so no further wait may start.
    expect(waits).toEqual(["wait-decision-1"]);
    expect(await statusOf(deps, event)).toBe("expired");

    const lateDecision = await deps.agentApi.decide(
      { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
      {
        job_id: event.jobId,
        tenant_id: event.tenantId,
        decision: "approved",
        approval_token: approvalToken,
      },
    );
    expect(lateDecision.ok).toBe(false);
    if (!lateDecision.ok) {
      expect(lateDecision.error.status).toBe(409);
      expect(lateDecision.error.code).toBe("JOB_NOT_AWAITING_APPROVAL");
    }
  });

  it("recovers approval on next poll iteration when event was missed", async () => {
    const deps = createTestDeps({
      agentApiUrl: services.agentApiUrl,
      docServiceUrl: services.docServiceUrl,
    });
    const event = await registerJobForTest(deps, {
      pdfBytes: makePdf({ pages: 1, text: "Race condition invoice 110000" }),
      subtotalAmount: "100000",
      taxAmount: "10000",
      totalAmount: "110000",
    });

    const waits: string[] = [];
    const fn = createDocumentReviewWorkflow(inngest, deps);
    const engine = new InngestTestEngine({
      function: fn,
      events: [jobRequestedEvent.create(event)],
      transformCtx: makeWaitTransformer(async (id) => {
        waits.push(id);
        if (id === "wait-decision-2") {
          const pending = await deps.agentApi.listPending({
            tenantId: event.tenantId,
            actorId: "approver-1",
            roles: ["approver"],
          });
          if (pending.ok && pending.value[0]) {
            await deps.agentApi.decide(
              { tenantId: event.tenantId, actorId: "approver-1", roles: ["approver"] },
              {
                job_id: event.jobId,
                tenant_id: event.tenantId,
                decision: "approved",
                approval_token: pending.value[0].approval_token,
              },
            );
          }
        }
        return null;
      }) as NonNullable<InngestTestEngine.Options["transformCtx"]>,
    });

    const { result } = await engine.execute();
    expect(result).toEqual({ status: "completed", jobId: event.jobId, created: true });
    // The very next ledger check must pick the decision up, not the 7-day expiry path.
    expect(waits).toEqual(["wait-decision-1", "wait-decision-2"]);
  });
});
