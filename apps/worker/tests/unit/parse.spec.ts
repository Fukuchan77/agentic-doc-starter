import { createHash } from "node:crypto";
import type { AgentApiClient } from "@starter/service-clients/agent-api";
import { BlobNotFoundError, createInMemoryBlobStore } from "@starter/service-clients/blob-store";
import type { DocServiceClient } from "@starter/service-clients/doc-service";
import { err, ok } from "@starter/service-clients/result";
import { describe, expect, it, vi } from "vitest";
import type { WorkflowDeps } from "../../src/deps.ts";
import { MAX_DOCUMENT_TEXT_LENGTH, MAX_EVIDENCE_REFS, parseStep } from "../../src/steps/parse.ts";

const JOB_ID = "00000000-0000-4000-8000-000000000001";
const TENANT_ID = "tenant-a";
const REQUESTER_ID = "user-req";
const BLOB_URI = `blob://documents/${TENANT_ID}/${JOB_ID}/document.pdf`;

function sha256(bytes: Uint8Array): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function makeEvidence(count: number) {
  return Array.from({ length: count }, (_, idx) => ({
    page_number: 1,
    x0: 0.1,
    y0: 0.1,
    x1: 0.5,
    y1: 0.2,
    snippet: `snippet-${idx}`,
  }));
}

function makeDeps(overrides: Partial<WorkflowDeps> = {}): WorkflowDeps {
  return {
    agentApi: {} as AgentApiClient,
    docService: {
      parse: vi.fn(),
    } as unknown as DocServiceClient,
    blobStore: createInMemoryBlobStore(),
    now: () => new Date("2026-01-01T00:00:00.000Z"),
    ...overrides,
  };
}

describe("parseStep", () => {
  it("returns DOCUMENT_HASH_MISMATCH without calling docService when SHA-256 differs", async () => {
    const deps = makeDeps();
    await deps.blobStore.put(BLOB_URI, new Uint8Array([1, 2, 3]));
    const parseSpy = vi.spyOn(deps.docService, "parse");

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: "0".repeat(64),
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("DOCUMENT_HASH_MISMATCH");
    }
    expect(parseSpy).toHaveBeenCalledTimes(0);
  });

  it("returns DOCUMENT_UNAVAILABLE when blob is missing", async () => {
    const deps = makeDeps();

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: "0".repeat(64),
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("DOCUMENT_UNAVAILABLE");
    }
  });

  it("rethrows unexpected blob store errors", async () => {
    const deps = makeDeps({
      blobStore: {
        put: vi.fn(),
        get: vi.fn().mockRejectedValue(new Error("storage down")),
      },
    });

    await expect(
      parseStep(deps, {
        tenantId: TENANT_ID,
        requesterId: REQUESTER_ID,
        documentBlobUri: BLOB_URI,
        documentSha256: "0".repeat(64),
      }),
    ).rejects.toThrow("storage down");
  });

  it("returns DOCUMENT_PARSE_FAILED for non-retriable 4xx errors", async () => {
    const bytes = new Uint8Array([10, 20, 30]);
    const deps = makeDeps();
    await deps.blobStore.put(BLOB_URI, bytes);
    vi.spyOn(deps.docService, "parse").mockResolvedValue(
      err({
        status: 422,
        code: "DOCUMENT_PARSE_FAILED",
        message: "corrupt pdf",
        retriable: false,
      }),
    );

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: sha256(bytes),
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("DOCUMENT_PARSE_FAILED");
    }
  });

  it("throws for retriable 5xx/network errors", async () => {
    const bytes = new Uint8Array([10, 20, 30]);
    const deps = makeDeps();
    await deps.blobStore.put(BLOB_URI, bytes);
    vi.spyOn(deps.docService, "parse").mockResolvedValue(
      err({
        status: 503,
        code: "HTTP_503",
        message: "overloaded",
        retriable: true,
      }),
    );

    await expect(
      parseStep(deps, {
        tenantId: TENANT_ID,
        requesterId: REQUESTER_ID,
        documentBlobUri: BLOB_URI,
        documentSha256: sha256(bytes),
      }),
    ).rejects.toThrow("overloaded");
  });

  it("returns EVIDENCE_UNAVAILABLE when all chunks have empty evidence", async () => {
    const bytes = new Uint8Array([5, 6, 7]);
    const deps = makeDeps();
    await deps.blobStore.put(BLOB_URI, bytes);
    vi.spyOn(deps.docService, "parse").mockResolvedValue(
      ok({
        filename: "document.pdf",
        sha256: sha256(bytes),
        chunk_count: 1,
        chunks: [{ node_id: "n1", text: "hello", evidence: [] }],
      }),
    );

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: sha256(bytes),
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("EVIDENCE_UNAVAILABLE");
    }
  });

  it("succeeds at exact 200,000 char boundary and caps evidence to first 50", async () => {
    const bytes = new Uint8Array([8, 9, 10]);
    const deps = makeDeps();
    await deps.blobStore.put(BLOB_URI, bytes);
    const exactText = "a".repeat(MAX_DOCUMENT_TEXT_LENGTH);
    vi.spyOn(deps.docService, "parse").mockResolvedValue(
      ok({
        filename: "document.pdf",
        sha256: sha256(bytes),
        chunk_count: 1,
        chunks: [{ node_id: "n1", text: exactText, evidence: makeEvidence(60) }],
      }),
    );

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: sha256(bytes),
    });

    expect(outcome.ok).toBe(true);
    if (outcome.ok) {
      expect(outcome.value.documentText.length).toBe(MAX_DOCUMENT_TEXT_LENGTH);
      expect(outcome.value.evidenceRefs).toHaveLength(MAX_EVIDENCE_REFS);
    }
  });

  it("returns DOCUMENT_TEXT_TOO_LONG at 200,001 chars", async () => {
    const bytes = new Uint8Array([8, 9, 11]);
    const deps = makeDeps();
    await deps.blobStore.put(BLOB_URI, bytes);
    const tooLong = "a".repeat(MAX_DOCUMENT_TEXT_LENGTH + 1);
    vi.spyOn(deps.docService, "parse").mockResolvedValue(
      ok({
        filename: "document.pdf",
        sha256: sha256(bytes),
        chunk_count: 1,
        chunks: [{ node_id: "n1", text: tooLong, evidence: makeEvidence(1) }],
      }),
    );

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: sha256(bytes),
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("DOCUMENT_TEXT_TOO_LONG");
    }
  });

  it("handles explicit BlobNotFoundError from custom store", async () => {
    const deps = makeDeps({
      blobStore: {
        put: vi.fn(),
        get: vi.fn().mockRejectedValue(new BlobNotFoundError(BLOB_URI)),
      },
    });

    const outcome = await parseStep(deps, {
      tenantId: TENANT_ID,
      requesterId: REQUESTER_ID,
      documentBlobUri: BLOB_URI,
      documentSha256: "0".repeat(64),
    });

    expect(outcome.ok).toBe(false);
    if (!outcome.ok) {
      expect(outcome.failure.code).toBe("DOCUMENT_UNAVAILABLE");
    }
  });
});
