import { createHash } from "node:crypto";
import type { AgentApiClient } from "@starter/service-clients/agent-api";
import { createInMemoryBlobStore } from "@starter/service-clients/blob-store";
import { err, ok } from "@starter/service-clients/result";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as getJob } from "@/app/api/jobs/[jobId]/route";
import { POST as createJob } from "@/app/api/jobs/route";
import { DEV_IDENTITY_COOKIE } from "@/lib/access/identity";
import { setServerDepsForTest } from "@/lib/server-deps";

const JOB_ID = "00000000-0000-4000-8000-000000000101";

function cookieHeader(
  tenantId = "tenant-a",
  actorId = "user-req",
  roles: string[] = ["requester"],
) {
  return `${DEV_IDENTITY_COOKIE}=${encodeURIComponent(JSON.stringify({ tenantId, actorId, roles }))}`;
}

function makeUploadRequest(
  filename = "orig-client-name.pdf",
  bytes: Uint8Array = new Uint8Array([1, 2, 3]),
  headers: Record<string, string> = {},
) {
  const form = new FormData();
  form.set("file", new File([new Uint8Array(bytes)], filename, { type: "application/pdf" }));
  form.set("subtotalAmount", "100000");
  form.set("taxAmount", "10000");
  form.set("totalAmount", "110000");
  return new Request("http://127.0.0.1:3000/api/jobs", {
    method: "POST",
    headers: {
      cookie: cookieHeader(),
      ...headers,
    },
    body: form,
  });
}

afterEach(() => {
  setServerDepsForTest(null);
});

describe("POST /api/jobs", () => {
  it("returns 401 without identity and 403 without requester role", async () => {
    setServerDepsForTest({
      agentApi: {} as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });

    const unauth = await createJob(
      new Request("http://127.0.0.1:3000/api/jobs", { method: "POST" }),
    );
    expect(unauth.status).toBe(401);
    expect(unauth.headers.get("cache-control")).toBe("no-store");

    const forbidden = await createJob(
      makeUploadRequest("a.pdf", new Uint8Array([1]), {
        cookie: cookieHeader("tenant-a", "user-app", ["approver"]),
      }),
    );
    expect(forbidden.status).toBe(403);
  });

  it("registers, stores sanitized blob URI, sends event with SHA-256, and marks dispatched", async () => {
    const bytes = new Uint8Array([9, 8, 7]);
    const expectedSha = createHash("sha256").update(bytes).digest("hex");
    const blobStore = createInMemoryBlobStore();
    const send = vi.fn().mockResolvedValue(undefined);
    const registerJob = vi
      .fn()
      .mockResolvedValue(ok({ job_id: JOB_ID, created: true, dispatched: false }));
    const markDispatched = vi.fn().mockResolvedValue(ok(undefined));

    setServerDepsForTest({
      agentApi: { registerJob, markDispatched } as unknown as AgentApiClient,
      blobStore,
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await createJob(
      makeUploadRequest("evil-name.pdf", bytes, { "idempotency-key": "idem-1" }),
    );
    expect(res.status).toBe(202);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(await res.json()).toEqual({ jobId: JOB_ID, status: "queued" });

    const expectedUri = `blob://documents/tenant-a/${JOB_ID}/document.pdf`;
    expect(Array.from(await blobStore.get(expectedUri))).toEqual(Array.from(bytes));
    expect(send).toHaveBeenCalledWith({
      id: `job-requested:${JOB_ID}`,
      name: "job/requested",
      data: {
        jobId: JOB_ID,
        tenantId: "tenant-a",
        requesterId: "user-req",
        documentBlobUri: expectedUri,
        documentSha256: expectedSha,
        subtotalAmount: "100000",
        taxAmount: "10000",
        totalAmount: "110000",
      },
    });
    expect(markDispatched).toHaveBeenCalledTimes(1);
    expect(registerJob.mock.calls[0]?.[1]).toMatchObject({
      document_sha256: expectedSha,
      subtotal_amount: "100000",
      tax_amount: "10000",
      total_amount: "110000",
    });
    expect(registerJob.mock.calls[0]?.[2]).toBe("idem-1");
  });

  it("stores and sends again when the earlier attempt was never dispatched", async () => {
    const send = vi.fn().mockResolvedValue(undefined);
    const put = vi.fn().mockResolvedValue(undefined);
    const markDispatched = vi.fn().mockResolvedValue(ok(undefined));
    setServerDepsForTest({
      agentApi: {
        registerJob: vi
          .fn()
          .mockResolvedValue(ok({ job_id: JOB_ID, created: false, dispatched: false })),
        markDispatched,
      } as unknown as AgentApiClient,
      blobStore: { put, get: vi.fn() },
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await createJob(makeUploadRequest());
    expect(res.status).toBe(202);
    expect(put).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledTimes(1);
    expect(markDispatched).toHaveBeenCalledTimes(1);
  });

  it("passes on the refusal of a reused key without storing or sending", async () => {
    const send = vi.fn();
    const put = vi.fn();
    setServerDepsForTest({
      agentApi: {
        registerJob: vi.fn().mockResolvedValue(
          err({
            status: 409,
            code: "IDEMPOTENCY_KEY_REUSED",
            message: "different content",
            retriable: false,
          }),
        ),
      } as unknown as AgentApiClient,
      blobStore: { put, get: vi.fn() },
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await createJob(makeUploadRequest());
    expect(res.status).toBe(409);
    expect((await res.json()).code).toBe("IDEMPOTENCY_KEY_REUSED");
    expect(put).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("returns 502 when only the event send or only the dispatch mark fails", async () => {
    const registerJob = vi
      .fn()
      .mockResolvedValue(ok({ job_id: JOB_ID, created: true, dispatched: false }));
    const markDispatched = vi.fn().mockResolvedValue(ok(undefined));
    const deps = {
      agentApi: { registerJob, markDispatched } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      env: { APP_ENV: "local" },
    };

    setServerDepsForTest({
      ...deps,
      inngestSender: { send: vi.fn().mockRejectedValue(new Error("inngest down")) },
    });
    const sendDown = await createJob(makeUploadRequest());
    expect(sendDown.status).toBe(502);
    expect((await sendDown.json()).code).toBe("UPSTREAM_UNAVAILABLE");
    expect(markDispatched).not.toHaveBeenCalled();

    markDispatched.mockResolvedValue(
      err({ status: 503, code: "HTTP_503", message: "down", retriable: true }),
    );
    setServerDepsForTest({
      ...deps,
      inngestSender: { send: vi.fn().mockResolvedValue(undefined) },
    });
    const markDown = await createJob(makeUploadRequest());
    expect(markDown.status).toBe(502);
    expect((await markDown.json()).code).toBe("UPSTREAM_UNAVAILABLE");
  });

  it("skips duplicate send on already-dispatched idempotent retry", async () => {
    const send = vi.fn();
    const put = vi.fn();
    setServerDepsForTest({
      agentApi: {
        registerJob: vi
          .fn()
          .mockResolvedValue(ok({ job_id: JOB_ID, created: false, dispatched: true })),
        markDispatched: vi.fn(),
      } as unknown as AgentApiClient,
      blobStore: { put, get: vi.fn() },
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const res = await createJob(makeUploadRequest("a.pdf", new Uint8Array([1, 2])));
    expect(res.status).toBe(202);
    expect(await res.json()).toEqual({ jobId: JOB_ID, status: "queued" });
    expect(put).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });

  it("returns 502 when Agent API, Blob, or Inngest fails", async () => {
    setServerDepsForTest({
      agentApi: {
        registerJob: vi
          .fn()
          .mockResolvedValue(
            err({ status: 503, code: "HTTP_503", message: "down", retriable: true }),
          ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });
    const apiDown = await createJob(makeUploadRequest());
    expect(apiDown.status).toBe(502);

    setServerDepsForTest({
      agentApi: {
        registerJob: vi
          .fn()
          .mockResolvedValue(ok({ job_id: JOB_ID, created: true, dispatched: false })),
      } as unknown as AgentApiClient,
      blobStore: { put: vi.fn().mockRejectedValue(new Error("blob down")), get: vi.fn() },
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });
    const blobDown = await createJob(makeUploadRequest());
    expect(blobDown.status).toBe(502);
  });

  it("returns 415/400 without calling register, blob, or inngest", async () => {
    const registerJob = vi.fn();
    const put = vi.fn();
    const send = vi.fn();
    setServerDepsForTest({
      agentApi: { registerJob } as unknown as AgentApiClient,
      blobStore: { put, get: vi.fn() },
      inngestSender: { send },
      env: { APP_ENV: "local" },
    });

    const badExt = await createJob(makeUploadRequest("a.html"));
    expect(badExt.status).toBe(415);
    expect(registerJob).not.toHaveBeenCalled();
    expect(put).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });
});

describe("GET /api/jobs/[jobId]", () => {
  it("returns status and failure code, maps cross-tenant 403/404 to identical 404, 5xx to 502", async () => {
    setServerDepsForTest({
      agentApi: {
        getJob: vi.fn().mockResolvedValue(
          ok({
            job_id: JOB_ID,
            status: "failed",
            failure: { code: "DOCUMENT_PARSE_FAILED", message: "corrupt" },
            requires_hitl: null,
            decision: null,
            awaiting_since: null,
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          }),
        ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });

    const okRes = await getJob(
      new Request(`http://127.0.0.1:3000/api/jobs/${JOB_ID}`, {
        headers: { cookie: cookieHeader() },
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(okRes.status).toBe(200);
    expect(await okRes.json()).toEqual({
      jobId: JOB_ID,
      status: "failed",
      failure: { code: "DOCUMENT_PARSE_FAILED", message: "corrupt" },
    });

    setServerDepsForTest({
      agentApi: {
        getJob: vi
          .fn()
          .mockResolvedValue(
            err({ status: 403, code: "TENANT_MISMATCH", message: "forbidden", retriable: false }),
          ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });
    const crossTenant = await getJob(
      new Request(`http://127.0.0.1:3000/api/jobs/${JOB_ID}`, {
        headers: { cookie: cookieHeader() },
      }),
      { params: Promise.resolve({ jobId: JOB_ID }) },
    );
    expect(crossTenant.status).toBe(404);
    expect(await crossTenant.json()).toEqual({ code: "JOB_NOT_FOUND", message: "Job not found" });

    // A job id that is not a UUID cannot name a job.
    setServerDepsForTest({
      agentApi: {
        getJob: vi
          .fn()
          .mockResolvedValue(
            err({ status: 422, code: "HTTP_422", message: "bad id", retriable: false }),
          ),
      } as unknown as AgentApiClient,
      blobStore: createInMemoryBlobStore(),
      inngestSender: { send: vi.fn() },
      env: { APP_ENV: "local" },
    });
    const malformed = await getJob(
      new Request("http://127.0.0.1:3000/api/jobs/not-a-uuid", {
        headers: { cookie: cookieHeader() },
      }),
      { params: Promise.resolve({ jobId: "not-a-uuid" }) },
    );
    expect(malformed.status).toBe(404);

    for (const failure of [
      { status: 503, code: "HTTP_503", message: "down", retriable: true },
      { status: 200, code: "INVALID_RESPONSE", message: "bad json", retriable: false },
    ]) {
      setServerDepsForTest({
        agentApi: {
          getJob: vi.fn().mockResolvedValue(err(failure)),
        } as unknown as AgentApiClient,
        blobStore: createInMemoryBlobStore(),
        inngestSender: { send: vi.fn() },
        env: { APP_ENV: "local" },
      });
      const upstreamDown = await getJob(
        new Request(`http://127.0.0.1:3000/api/jobs/${JOB_ID}`, {
          headers: { cookie: cookieHeader() },
        }),
        { params: Promise.resolve({ jobId: JOB_ID }) },
      );
      expect(upstreamDown.status).toBe(502);
      expect((await upstreamDown.json()).code).toBe("UPSTREAM_UNAVAILABLE");
    }
  });
});
