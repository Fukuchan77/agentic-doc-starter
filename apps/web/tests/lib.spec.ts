import { describe, expect, it, vi } from "vitest";
import { errorResponse, jsonNoStore, noContentNoStore } from "@/lib/http";
import { sendApprovalDecided, sendJobRequested } from "@/lib/inngest";
import { getServerDeps, setServerDepsForTest } from "@/lib/server-deps";

describe("http helpers", () => {
  it("always sets Cache-Control: no-store", async () => {
    const okRes = jsonNoStore({ ok: true }, 201);
    expect(okRes.status).toBe(201);
    expect(okRes.headers.get("cache-control")).toBe("no-store");

    const emptyRes = noContentNoStore();
    expect(emptyRes.status).toBe(204);
    expect(emptyRes.headers.get("cache-control")).toBe("no-store");

    const errRes = errorResponse(400, "BAD", "invalid", ["issue-1"]);
    expect(errRes.status).toBe(400);
    expect(errRes.headers.get("cache-control")).toBe("no-store");
    expect(await errRes.json()).toEqual({
      code: "BAD",
      message: "invalid",
      issues: ["issue-1"],
    });

    const errNoIssues = errorResponse(404, "NOT_FOUND", "missing");
    expect(await errNoIssues.json()).toEqual({ code: "NOT_FOUND", message: "missing" });
  });
});

describe("inngest sender helpers", () => {
  it("attaches deterministic deduplication event IDs", async () => {
    const send = vi.fn().mockResolvedValue(undefined);
    const jobId = "00000000-0000-4000-8000-000000000099";

    await sendJobRequested(
      { send },
      {
        jobId,
        tenantId: "t1",
        requesterId: "u1",
        documentBlobUri: `blob://documents/t1/${jobId}/document.pdf`,
        documentSha256: "a".repeat(64),
        subtotalAmount: "100",
        taxAmount: "10",
        totalAmount: "110",
      },
    );
    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({
        id: `job-requested:${jobId}`,
        name: "job/requested",
      }),
    );

    await sendApprovalDecided(
      { send },
      {
        jobId,
        tenantId: "t1",
        approverId: "u2",
        decision: "approved",
        ledgerHash: "b".repeat(64),
      },
    );
    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({
        id: `approval-decided:${jobId}`,
        name: "job/approval.decided",
      }),
    );
  });
});

describe("getServerDeps", () => {
  it("validates env on call and supports test overrides", () => {
    setServerDepsForTest(null);
    expect(() => getServerDeps({})).toThrow();

    const valid = {
      AGENT_API_BASE_URL: "http://127.0.0.1:8000",
      DOC_SERVICE_BASE_URL: "http://127.0.0.1:8001",
      AZURE_STORAGE_CONNECTION_STRING:
        "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;",
      BLOB_CONTAINER: "documents",
      INNGEST_BASE_URL: "http://127.0.0.1:8288",
      INNGEST_DEV: "1",
      APP_ENV: "local",
    };
    expect(() => getServerDeps({ ...valid, AGENT_API_BASE_URL: "not-a-url" })).toThrow();
    expect(() => getServerDeps({ ...valid, APP_ENV: undefined })).toThrow();

    const deps = getServerDeps(valid);
    expect(deps.agentApi).toBeDefined();
    expect(deps.blobStore).toBeDefined();
    expect(deps.inngestSender).toBeDefined();
  });
});
