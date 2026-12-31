import { describe, expect, it, vi } from "vitest";
import {
  createAgentApiClient,
  DEFAULT_AGENT_TIMEOUT_MS,
  DEFAULT_ANALYZE_TIMEOUT_MS,
} from "../src/agent-api.ts";
import type { CallerContext } from "../src/context.ts";

const WORKFLOW_CTX: CallerContext = {
  tenantId: "tenant-a",
  actorId: "worker-1",
  roles: ["workflow"],
};

const REQUESTER_CTX: CallerContext = {
  tenantId: "tenant-a",
  actorId: "requester-1",
  roles: ["requester"],
};

const APPROVER_CTX: CallerContext = {
  tenantId: "tenant-a",
  actorId: "approver-1",
  roles: ["approver"],
};

const JOB_ID = "11111111-1111-4111-8111-111111111111";

const SAMPLE_PROPOSAL = {
  job_id: JOB_ID,
  category: "operating_expense" as const,
  subtotal_amount: "100000.00",
  tax_amount: "10000.00",
  total_amount: "110000.00",
  summary: "Cloud infrastructure invoice",
  confidence: 0.94,
  evidence_refs: [
    {
      page_number: 1,
      x0: 0.1,
      y0: 0.2,
      x1: 0.5,
      y1: 0.3,
      snippet: "Total 110000.00",
    },
  ],
  deterministic_checks: [
    {
      rule_code: "AMOUNT_TOTAL_MATCH",
      status: "pass" as const,
      message: "Totals match",
    },
  ],
  requires_hitl: true,
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("createAgentApiClient", () => {
  it("sends correct method, path, contextHeaders, and Idempotency-Key across all methods", async () => {
    const calls: Array<{ url: string; method: string; headers: Headers; body: string | null }> = [];
    const fetchFn = vi.fn<typeof fetch>(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const body = typeof init?.body === "string" ? init.body : null;
      calls.push({ url, method: init?.method ?? "GET", headers, body });

      if (url.endsWith("/api/v1/jobs") && init?.method === "POST") {
        return jsonResponse({ job_id: JOB_ID, created: true, dispatched: false }, 201);
      }
      if (url.endsWith(`/api/v1/jobs/${JOB_ID}/dispatched`)) {
        return new Response(null, { status: 204 });
      }
      if (url.endsWith(`/api/v1/jobs/${JOB_ID}`) && init?.method === "GET") {
        return jsonResponse({
          job_id: JOB_ID,
          status: "awaiting_approval",
          requires_hitl: true,
          failure: null,
          decision: null,
          awaiting_since: "2026-01-01T00:00:00Z",
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        });
      }
      if (url.endsWith(`/api/v1/jobs/${JOB_ID}/status`)) {
        return jsonResponse({
          job_id: JOB_ID,
          status: "analyzing",
          requires_hitl: null,
          failure: null,
          decision: null,
          awaiting_since: null,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:01Z",
        });
      }
      if (url.endsWith("/api/v1/proposals/analyze")) {
        return jsonResponse(SAMPLE_PROPOSAL);
      }
      if (url.endsWith("/api/v1/approvals/decide")) {
        return jsonResponse({
          job_id: JOB_ID,
          decision: "approved",
          ledger_hash: "a".repeat(64),
          recorded_at: "2026-01-01T00:01:00Z",
        });
      }
      if (url.endsWith("/api/v1/approvals/pending")) {
        return jsonResponse([
          {
            job_id: JOB_ID,
            requester_id: "requester-1",
            proposal: SAMPLE_PROPOSAL,
            approval_token: "t".repeat(43),
            awaiting_since: "2026-01-01T00:00:00Z",
            is_own_job: false,
          },
        ]);
      }
      if (url.endsWith(`/api/v1/jobs/${JOB_ID}/ledger`)) {
        return jsonResponse({
          entries: [
            {
              job_id: JOB_ID,
              tenant_id: "tenant-a",
              requester_id: "requester-1",
              approver_id: "approver-1",
              decision: "approved",
              recorded_at: "2026-01-01T00:01:00Z",
              prev_hash: "0".repeat(64),
              entry_hash: "a".repeat(64),
            },
          ],
          integrity: { valid: true, entry_count: 1, first_invalid_index: null },
        });
      }
      if (url.endsWith(`/api/v1/jobs/${JOB_ID}/commit`)) {
        return jsonResponse({
          job_id: JOB_ID,
          created: true,
          committed_at: "2026-01-01T00:02:00Z",
        });
      }
      throw new Error(`Unexpected request: ${init?.method} ${url}`);
    });

    const client = createAgentApiClient({ baseUrl: "http://127.0.0.1:8000/", fetchFn });

    const reg = await client.registerJob(
      REQUESTER_CTX,
      {
        job_id: JOB_ID,
        tenant_id: "tenant-a",
        document_blob_uri: `blob://documents/tenant-a/${JOB_ID}/document.pdf`,
        document_sha256: "b".repeat(64),
        subtotal_amount: "100000.00",
        tax_amount: "10000.00",
        total_amount: "110000.00",
      },
      "idem-key-1234",
    );
    expect(reg).toEqual({ ok: true, value: { job_id: JOB_ID, created: true, dispatched: false } });

    const disp = await client.markDispatched(REQUESTER_CTX, JOB_ID);
    expect(disp).toEqual({ ok: true, value: undefined });

    const job = await client.getJob(WORKFLOW_CTX, JOB_ID);
    expect(job.ok).toBe(true);

    const updated = await client.updateStatus(WORKFLOW_CTX, JOB_ID, { status: "analyzing" });
    expect(updated.ok).toBe(true);

    const analyzed = await client.analyze(WORKFLOW_CTX, {
      job_id: JOB_ID,
      tenant_id: "tenant-a",
      document_text: "Invoice text",
      subtotal_amount: "100000.00",
      tax_amount: "10000.00",
      total_amount: "110000.00",
      evidence_refs: SAMPLE_PROPOSAL.evidence_refs,
    });
    expect(analyzed.ok).toBe(true);
    if (analyzed.ok) {
      expect(typeof analyzed.value.total_amount).toBe("string");
      expect(analyzed.value.total_amount).toBe("110000.00");
    }

    const decideInput = {
      job_id: JOB_ID,
      tenant_id: "tenant-a",
      decision: "approved" as const,
      approval_token: "t".repeat(43),
      comment: "LGTM",
      requester_id: "should-be-stripped",
      approver_id: "should-be-stripped",
    };
    const decided = await client.decide(APPROVER_CTX, decideInput);
    expect(decided.ok).toBe(true);

    const pending = await client.listPending(APPROVER_CTX);
    expect(pending.ok).toBe(true);

    const ledger = await client.getLedger(APPROVER_CTX, JOB_ID);
    expect(ledger.ok).toBe(true);

    const committed = await client.commit(WORKFLOW_CTX, JOB_ID);
    expect(committed.ok).toBe(true);

    expect(calls).toHaveLength(9);
    expect(calls[0]?.method).toBe("POST");
    expect(calls[0]?.url).toBe("http://127.0.0.1:8000/api/v1/jobs");
    expect(calls[0]?.headers.get("Idempotency-Key")).toBe("idem-key-1234");
    expect(calls[0]?.headers.get("X-Dev-Tenant-Id")).toBe("tenant-a");
    expect(calls[0]?.headers.get("X-Dev-Actor-Id")).toBe("requester-1");
    expect(calls[0]?.headers.get("X-Dev-Roles")).toBe("requester");

    expect(calls[5]?.method).toBe("POST");
    expect(calls[5]?.url).toBe("http://127.0.0.1:8000/api/v1/approvals/decide");
    const decideBody: unknown = JSON.parse(calls[5]?.body ?? "{}");
    expect(decideBody).not.toHaveProperty("requester_id");
    expect(decideBody).not.toHaveProperty("approver_id");
    expect(decideBody).toMatchObject({ comment: "LGTM", decision: "approved" });
  });

  it("returns INVALID_RESPONSE when 2xx payload fails Zod validation", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () =>
      jsonResponse({
        job_id: JOB_ID,
        decision: "approved",
        recorded_at: "2026-01-01T00:01:00Z",
      }),
    );
    const client = createAgentApiClient({ baseUrl: "http://127.0.0.1:8000", fetchFn });

    const result = await client.decide(APPROVER_CTX, {
      job_id: JOB_ID,
      tenant_id: "tenant-a",
      decision: "approved",
      approval_token: "t".repeat(43),
    });

    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe("INVALID_RESPONSE");
      expect(result.error.retriable).toBe(false);
    }
  });

  it("rejects numeric monetary values in 2xx proposal responses", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () =>
      jsonResponse({
        ...SAMPLE_PROPOSAL,
        total_amount: 110000,
      }),
    );
    const client = createAgentApiClient({ baseUrl: "http://127.0.0.1:8000", fetchFn });

    const result = await client.analyze(WORKFLOW_CTX, {
      job_id: JOB_ID,
      tenant_id: "tenant-a",
      document_text: "Invoice text",
      subtotal_amount: "100000.00",
      tax_amount: "10000.00",
      total_amount: "110000.00",
      evidence_refs: SAMPLE_PROPOSAL.evidence_refs,
    });

    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe("INVALID_RESPONSE");
    }
  });

  it("preserves 4xx domain error codes as non-retriable and marks 5xx/network as retriable", async () => {
    const fetch403 = vi.fn<typeof fetch>(async () =>
      jsonResponse(
        { code: "SEPARATION_OF_DUTIES_VIOLATION", message: "Requester cannot approve" },
        403,
      ),
    );
    const client403 = createAgentApiClient({ baseUrl: "http://127.0.0.1:8000", fetchFn: fetch403 });
    const res403 = await client403.decide(APPROVER_CTX, {
      job_id: JOB_ID,
      tenant_id: "tenant-a",
      decision: "approved",
      approval_token: "t".repeat(43),
    });
    expect(res403).toEqual({
      ok: false,
      error: {
        status: 403,
        code: "SEPARATION_OF_DUTIES_VIOLATION",
        message: "Requester cannot approve",
        retriable: false,
      },
    });

    const fetch500 = vi.fn<typeof fetch>(
      async () => new Response("bad gateway html", { status: 502, statusText: "Bad Gateway" }),
    );
    const client500 = createAgentApiClient({ baseUrl: "http://127.0.0.1:8000", fetchFn: fetch500 });
    const res500 = await client500.getJob(WORKFLOW_CTX, JOB_ID);
    expect(res500.ok).toBe(false);
    if (!res500.ok) {
      expect(res500.error.status).toBe(502);
      expect(res500.error.code).toBe("HTTP_502");
      expect(res500.error.retriable).toBe(true);
    }

    const fetchNet = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    const clientNet = createAgentApiClient({ baseUrl: "http://127.0.0.1:8000", fetchFn: fetchNet });
    const resNet = await clientNet.getJob(WORKFLOW_CTX, JOB_ID);
    expect(resNet.ok).toBe(false);
    if (!resNet.ok) {
      expect(resNet.error.status).toBeNull();
      expect(resNet.error.code).toBe("NETWORK_ERROR");
      expect(resNet.error.retriable).toBe(true);
    }
  });

  it("uses 270s timeout for analyze, 10s for others, and maps aborts to TIMEOUT", async () => {
    expect(DEFAULT_ANALYZE_TIMEOUT_MS).toBe(270_000);
    expect(DEFAULT_AGENT_TIMEOUT_MS).toBe(10_000);

    const setTimeoutSpy = vi.spyOn(globalThis, "setTimeout");
    const fetchFast = vi.fn<typeof fetch>(async () => jsonResponse(SAMPLE_PROPOSAL));
    const clientFast = createAgentApiClient({
      baseUrl: "http://127.0.0.1:8000",
      fetchFn: fetchFast,
    });
    await clientFast.analyze(WORKFLOW_CTX, {
      job_id: JOB_ID,
      tenant_id: "tenant-a",
      document_text: "Invoice text",
      subtotal_amount: "100000.00",
      tax_amount: "10000.00",
      total_amount: "110000.00",
      evidence_refs: SAMPLE_PROPOSAL.evidence_refs,
    });
    expect(setTimeoutSpy).toHaveBeenCalledWith(expect.any(Function), 270_000);
    setTimeoutSpy.mockRestore();

    const fetchHang = vi.fn<typeof fetch>((_input, init) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      });
    });
    const clientHang = createAgentApiClient({
      baseUrl: "http://127.0.0.1:8000",
      fetchFn: fetchHang,
    });
    const res = await clientHang.getJob(WORKFLOW_CTX, JOB_ID, { timeoutMs: 20 });
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.error.code).toBe("TIMEOUT");
      expect(res.error.retriable).toBe(true);
    }
  });
});

function brokenBodyResponse(error: Error): Response {
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('{"job_id":'));
      controller.error(error);
    },
  });
  return new Response(stream, { status: 200 });
}

/** Sends headers, then never finishes the body until the request is aborted. */
const stalledBodyFetch: typeof fetch = async (_input, init) => {
  const stream = new ReadableStream({
    start(controller) {
      init?.signal?.addEventListener("abort", () => {
        controller.error(new DOMException("aborted", "AbortError"));
      });
    },
  });
  return new Response(stream, { status: 200 });
};

describe("createAgentApiClient body failures", () => {
  it("treats a connection lost mid-body as retriable", async () => {
    const client = createAgentApiClient({
      baseUrl: "http://api.test",
      fetchFn: async () => brokenBodyResponse(new TypeError("terminated")),
    });

    const result = await client.getJob(WORKFLOW_CTX, JOB_ID);

    expect(result).toMatchObject({
      ok: false,
      error: { code: "NETWORK_ERROR", retriable: true },
    });
  });

  it("applies the time limit while reading the body", async () => {
    const client = createAgentApiClient({
      baseUrl: "http://api.test",
      fetchFn: stalledBodyFetch,
      defaultTimeoutMs: 50,
    });

    const result = await client.getJob(WORKFLOW_CTX, JOB_ID);

    expect(result).toMatchObject({ ok: false, error: { code: "TIMEOUT", retriable: true } });
  }, 2_000);
});
