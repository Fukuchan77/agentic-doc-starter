import { describe, expect, it, vi } from "vitest";
import type { CallerContext } from "../src/context.ts";
import { createDocServiceClient, DEFAULT_PARSE_TIMEOUT_MS } from "../src/doc-service.ts";

const WORKFLOW_CTX: CallerContext = {
  tenantId: "tenant-a",
  actorId: "worker-1",
  roles: ["workflow"],
};

describe("createDocServiceClient", () => {
  it("posts multipart/form-data with document{extension} filename and validates response", async () => {
    let capturedUrl = "";
    let capturedMethod = "";
    let capturedHeaders = new Headers();
    let capturedFileName = "";

    const fetchFn = vi.fn<typeof fetch>(async (input, init) => {
      capturedUrl = typeof input === "string" ? input : input.toString();
      capturedMethod = init?.method ?? "";
      capturedHeaders = new Headers(init?.headers);
      if (init?.body instanceof FormData) {
        const entry = init.body.get("file");
        if (entry instanceof File) {
          capturedFileName = entry.name;
        }
      }
      return new Response(
        JSON.stringify({
          filename: "document.pdf",
          sha256: "c".repeat(64),
          chunk_count: 1,
          chunks: [
            {
              node_id: "chunk-0",
              text: "Total 110000.00",
              evidence: [
                {
                  page_number: 1,
                  x0: 0.1,
                  y0: 0.2,
                  x1: 0.6,
                  y1: 0.3,
                  snippet: "Total 110000.00",
                },
              ],
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    const client = createDocServiceClient({ baseUrl: "http://127.0.0.1:8001/", fetchFn });
    const result = await client.parse(WORKFLOW_CTX, {
      bytes: new TextEncoder().encode("%PDF-1.4"),
      extension: ".pdf",
    });

    expect(capturedMethod).toBe("POST");
    expect(capturedUrl).toBe("http://127.0.0.1:8001/api/v1/parse");
    expect(capturedHeaders.get("X-Dev-Tenant-Id")).toBe("tenant-a");
    expect(capturedFileName).toBe("document.pdf");
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.value.chunk_count).toBe(1);
      expect(result.value.chunks[0]?.node_id).toBe("chunk-0");
    }
  });

  it("maps 4xx as non-retriable, 5xx/503/network as retriable, and invalid JSON as INVALID_RESPONSE", async () => {
    const client415 = createDocServiceClient({
      baseUrl: "http://127.0.0.1:8001",
      fetchFn: vi.fn<typeof fetch>(
        async () =>
          new Response(JSON.stringify({ code: "UNSUPPORTED_MEDIA_TYPE", message: "Bad ext" }), {
            status: 415,
          }),
      ),
    });
    const res415 = await client415.parse(WORKFLOW_CTX, {
      bytes: new Uint8Array([1, 2]),
      extension: ".pdf",
    });
    expect(res415.ok).toBe(false);
    if (!res415.ok) {
      expect(res415.error.status).toBe(415);
      expect(res415.error.code).toBe("UNSUPPORTED_MEDIA_TYPE");
      expect(res415.error.retriable).toBe(false);
    }

    const client503 = createDocServiceClient({
      baseUrl: "http://127.0.0.1:8001",
      fetchFn: vi.fn<typeof fetch>(
        async () => new Response("busy", { status: 503, statusText: "Service Unavailable" }),
      ),
    });
    const res503 = await client503.parse(WORKFLOW_CTX, {
      bytes: new Uint8Array([1, 2]),
      extension: ".pdf",
    });
    expect(res503.ok).toBe(false);
    if (!res503.ok) {
      expect(res503.error.status).toBe(503);
      expect(res503.error.retriable).toBe(true);
    }

    const clientNet = createDocServiceClient({
      baseUrl: "http://127.0.0.1:8001",
      fetchFn: vi.fn<typeof fetch>(async () => {
        throw new Error("connection refused");
      }),
    });
    const resNet = await clientNet.parse(WORKFLOW_CTX, {
      bytes: new Uint8Array([1, 2]),
      extension: ".pdf",
    });
    expect(resNet.ok).toBe(false);
    if (!resNet.ok) {
      expect(resNet.error.code).toBe("NETWORK_ERROR");
      expect(resNet.error.retriable).toBe(true);
    }

    const clientBad = createDocServiceClient({
      baseUrl: "http://127.0.0.1:8001",
      fetchFn: vi.fn<typeof fetch>(
        async () =>
          new Response(JSON.stringify({ filename: "document.pdf" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
      ),
    });
    const resBad = await clientBad.parse(WORKFLOW_CTX, {
      bytes: new Uint8Array([1, 2]),
      extension: ".pdf",
    });
    expect(resBad.ok).toBe(false);
    if (!resBad.ok) {
      expect(resBad.error.code).toBe("INVALID_RESPONSE");
      expect(resBad.error.retriable).toBe(false);
    }
  });

  it("defaults parse timeout to 270s and maps abort to TIMEOUT", async () => {
    expect(DEFAULT_PARSE_TIMEOUT_MS).toBe(270_000);

    const fetchHang = vi.fn<typeof fetch>((_input, init) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      });
    });
    const client = createDocServiceClient({ baseUrl: "http://127.0.0.1:8001", fetchFn: fetchHang });
    const res = await client.parse(
      WORKFLOW_CTX,
      { bytes: new Uint8Array([1, 2]), extension: ".pdf" },
      { timeoutMs: 20 },
    );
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

describe("createDocServiceClient body failures", () => {
  const input = { bytes: new Uint8Array([1]), extension: ".pdf" } as const;

  it("treats a connection lost mid-body as retriable", async () => {
    const client = createDocServiceClient({
      baseUrl: "http://doc.test",
      fetchFn: async () => brokenBodyResponse(new TypeError("terminated")),
    });

    const result = await client.parse(WORKFLOW_CTX, input);

    expect(result).toMatchObject({
      ok: false,
      error: { code: "NETWORK_ERROR", retriable: true },
    });
  });

  it("reports a body that stalls past the limit as a timeout", async () => {
    const client = createDocServiceClient({
      baseUrl: "http://doc.test",
      fetchFn: stalledBodyFetch,
      parseTimeoutMs: 50,
    });

    const result = await client.parse(WORKFLOW_CTX, input);

    expect(result).toMatchObject({ ok: false, error: { code: "TIMEOUT", retriable: true } });
  }, 2_000);
});
