import type { AgentApiClient } from "@starter/service-clients/agent-api";
import { createInMemoryBlobStore } from "@starter/service-clients/blob-store";
import { err, ok } from "@starter/service-clients/result";
import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as decideJob } from "@/app/api/approvals/[jobId]/decision/route";
import { GET as listApprovals } from "@/app/api/approvals/route";
import { DEV_IDENTITY_COOKIE } from "@/lib/access/identity";
import { setServerDepsForTest } from "@/lib/server-deps";

const JOB_ID = "00000000-0000-4000-8000-000000000202";

function cookieHeader(roles: string[] = ["approver"], actorId = "approver-1") {
  return `${DEV_IDENTITY_COOKIE}=${encodeURIComponent(JSON.stringify({ tenantId: "tenant-a", actorId, roles }))}`;
}

afterEach(() => {
  setServerDepsForTest(null);
});

describe("GET /api/approvals", () => {
  it("enforces auth and approver role and maps pending list", async () => {
    setServerDepsForTest({
      agentApi: {
        listPending: vi.fn().mockResolvedValue(
          ok([
            {
              job_id: JOB_ID,
              requester_id: "req-1",
              proposal: {
                job_id: JOB_ID,
                category: "operating_expense",
                subtotal_amount: "100",
                tax_amount: "10",
                total_amount: "110",
                summary: "ok",
                confidence: 0.9,
                evidence_refs: [],
                deterministic_checks: [],
                requires_hitl: true,
              },
              approval_token: "secret-token-value",
              awaiting_since: "2026-01-01T00:00:00Z",
              is_own_job: true,
            },
          ]),
        ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });

    const unauth = await listApprovals(new Request("http://127.0.0.1:3000/api/approvals"));
    expect(unauth.status).toBe(401);

    const forbidden = await listApprovals(
      new Request("http://127.0.0.1:3000/api/approvals", {
        headers: { cookie: cookieHeader(["requester"]) },
      }),
    );
    expect(forbidden.status).toBe(403);

    const okRes = await listApprovals(
      new Request("http://127.0.0.1:3000/api/approvals", {
        headers: { cookie: cookieHeader(["approver"]) },
      }),
    );
    expect(okRes.status).toBe(200);
    expect(okRes.headers.get("cache-control")).toBe("no-store");
    const items = (await okRes.json()) as Array<{ jobId: string; isOwnJob: boolean }>;
    expect(items).toHaveLength(1);
    expect(items[0]?.jobId).toBe(JOB_ID);
    expect(items[0]?.isOwnJob).toBe(true);
  });

  it("returns 502 when the Agent API is unavailable", async () => {
    setServerDepsForTest({
      agentApi: {
        listPending: vi
          .fn()
          .mockResolvedValue(
            err({ status: 503, code: "HTTP_503", message: "down", retriable: true }),
          ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });
    const res = await listApprovals(
      new Request("http://127.0.0.1:3000/api/approvals", { headers: { cookie: cookieHeader() } }),
    );
    expect(res.status).toBe(502);
    expect((await res.json()).code).toBe("UPSTREAM_UNAVAILABLE");
  });
});

describe("POST /api/approvals/[jobId]/decision", () => {
  it("sends job/approval.decided without approvalToken on 200", async () => {
    const send = vi.fn().mockResolvedValue(undefined);
    setServerDepsForTest({
      agentApi: {
        decide: vi.fn().mockResolvedValue(
          ok({
            job_id: JOB_ID,
            decision: "approved",
            ledger_hash: "a".repeat(64),
            recorded_at: "2026-01-01T01:00:00Z",
          }),
        ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await decideJob(
      new Request(`http://127.0.0.1:3000/api/approvals/${JOB_ID}/decision`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          cookie: cookieHeader(),
        },
        body: JSON.stringify({
          decision: "approved",
          approvalToken: "tok-secret-123",
          comment: "looks good",
        }),
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({
      jobId: JOB_ID,
      decision: "approved",
      ledgerHash: "a".repeat(64),
      recordedAt: "2026-01-01T01:00:00Z",
      eventDelivered: true,
    });
    expect(send).toHaveBeenCalledTimes(1);
    const sentPayload = send.mock.calls[0]?.[0] as { id: string; data: Record<string, unknown> };
    expect(sentPayload.id).toBe(`approval-decided:${JOB_ID}`);
    expect(sentPayload.data.approvalToken).toBeUndefined();
    expect(sentPayload.data.approval_token).toBeUndefined();
  });

  it("passes through 403/409 without sending event", async () => {
    const send = vi.fn();
    setServerDepsForTest({
      agentApi: {
        decide: vi.fn().mockResolvedValue(
          err({
            status: 403,
            code: "SEPARATION_OF_DUTIES_VIOLATION",
            message: "same user",
            retriable: false,
          }),
        ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await decideJob(
      new Request(`http://127.0.0.1:3000/api/approvals/${JOB_ID}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json", cookie: cookieHeader() },
        body: JSON.stringify({ decision: "approved", approvalToken: "tok" }),
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(res.status).toBe(403);
    expect((await res.json()).code).toBe("SEPARATION_OF_DUTIES_VIOLATION");
    expect(send).not.toHaveBeenCalled();
  });

  it("retries event delivery 3 times and returns 200 with eventDelivered:false without logging token", async () => {
    const sentAt: number[] = [];
    const send = vi.fn().mockImplementation(async () => {
      sentAt.push(performance.now());
      throw new Error("inngest down");
    });
    const stderrSpy = vi.spyOn(process.stderr, "write").mockReturnValue(true);

    setServerDepsForTest({
      agentApi: {
        decide: vi.fn().mockResolvedValue(
          ok({
            job_id: JOB_ID,
            decision: "rejected",
            ledger_hash: "c".repeat(64),
            recorded_at: "2026-01-01T01:00:00Z",
          }),
        ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await decideJob(
      new Request(`http://127.0.0.1:3000/api/approvals/${JOB_ID}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json", cookie: cookieHeader() },
        body: JSON.stringify({ decision: "rejected", approvalToken: "TOP-SECRET-TOKEN" }),
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(res.status).toBe(200);
    expect((await res.json()).eventDelivered).toBe(false);
    expect(send).toHaveBeenCalledTimes(3);
    const gaps = sentAt.slice(1).map((at, index) => at - (sentAt[index] ?? at));
    // Timers may fire slightly early, so allow a small margin below 200 ms.
    expect(Math.min(...gaps)).toBeGreaterThanOrEqual(190);
    const logged = stderrSpy.mock.calls.map((c) => String(c[0])).join("");
    expect(logged).toContain("approval_event_delivery_failed");
    expect(logged).not.toContain("TOP-SECRET-TOKEN");
    stderrSpy.mockRestore();
  });

  it("rejects invalid decision enum and comment over 1000 chars with 400", async () => {
    setServerDepsForTest({
      agentApi: {} as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });

    const badEnum = await decideJob(
      new Request(`http://127.0.0.1:3000/api/approvals/${JOB_ID}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json", cookie: cookieHeader() },
        body: JSON.stringify({ decision: "maybe", approvalToken: "tok" }),
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(badEnum.status).toBe(400);

    const longComment = await decideJob(
      new Request(`http://127.0.0.1:3000/api/approvals/${JOB_ID}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json", cookie: cookieHeader() },
        body: JSON.stringify({
          decision: "approved",
          approvalToken: "tok",
          comment: "x".repeat(1001),
        }),
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(longComment.status).toBe(400);
  });

  it("maps INVALID_RESPONSE and retriable upstream errors to 502", async () => {
    setServerDepsForTest({
      agentApi: {
        decide: vi
          .fn()
          .mockResolvedValue(
            err({ status: 200, code: "INVALID_RESPONSE", message: "bad json", retriable: false }),
          ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });

    const res = await decideJob(
      new Request(`http://127.0.0.1:3000/api/approvals/${JOB_ID}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json", cookie: cookieHeader() },
        body: JSON.stringify({ decision: "approved", approvalToken: "tok" }),
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(res.status).toBe(502);
  });
});
