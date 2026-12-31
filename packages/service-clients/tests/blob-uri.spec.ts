import { describe, expect, it } from "vitest";
import { documentBlobUri, parseBlobUri } from "../src/blob-uri.ts";
import { contextHeaders } from "../src/context.ts";
import {
  err,
  isRetriableStatus,
  ok,
  serviceErrorFromNetwork,
  serviceErrorFromResponse,
  serviceErrorFromStatus,
} from "../src/result.ts";

const SAMPLE_JOB_ID = "11111111-1111-4111-8111-111111111111";

describe("contextHeaders", () => {
  it("formats CallerContext into dev headers with comma-separated roles", () => {
    expect(
      contextHeaders({
        tenantId: "t1",
        actorId: "u1",
        roles: ["requester", "approver"],
      }),
    ).toEqual({
      "X-Dev-Tenant-Id": "t1",
      "X-Dev-Actor-Id": "u1",
      "X-Dev-Roles": "requester,approver",
    });
  });

  it("handles a single workflow role", () => {
    expect(
      contextHeaders({
        tenantId: "tenant-a",
        actorId: "worker-1",
        roles: ["workflow"],
      }),
    ).toEqual({
      "X-Dev-Tenant-Id": "tenant-a",
      "X-Dev-Actor-Id": "worker-1",
      "X-Dev-Roles": "workflow",
    });
  });
});

describe("Result and ServiceError", () => {
  it("constructs ok and err variants", () => {
    const success = ok({ id: "abc" });
    expect(success.ok).toBe(true);
    if (success.ok) {
      expect(success.value).toEqual({ id: "abc" });
    }

    const failure = err(serviceErrorFromStatus(403, "FORBIDDEN_ROLE", "Access denied"));
    expect(failure.ok).toBe(false);
    if (!failure.ok) {
      expect(failure.error).toEqual({
        status: 403,
        code: "FORBIDDEN_ROLE",
        message: "Access denied",
        retriable: false,
      });
    }
  });

  it("marks status >= 500 as retriable and 4xx as non-retriable", () => {
    expect(isRetriableStatus(500)).toBe(true);
    expect(isRetriableStatus(502)).toBe(true);
    expect(isRetriableStatus(503)).toBe(true);
    expect(isRetriableStatus(400)).toBe(false);
    expect(isRetriableStatus(403)).toBe(false);
    expect(isRetriableStatus(404)).toBe(false);
    expect(isRetriableStatus(409)).toBe(false);
    expect(isRetriableStatus(422)).toBe(false);

    expect(serviceErrorFromStatus(503, "UNAVAILABLE", "Try later").retriable).toBe(true);
    expect(serviceErrorFromStatus(409, "ALREADY_DECIDED", "Already decided").retriable).toBe(false);
  });

  it("marks network errors as retriable with null status", () => {
    const error = serviceErrorFromNetwork(new Error("connect ECONNREFUSED"));
    expect(error).toEqual({
      status: null,
      code: "NETWORK_ERROR",
      message: "connect ECONNREFUSED",
      retriable: true,
    });

    const timeoutError = serviceErrorFromNetwork("Timed out", "TIMEOUT");
    expect(timeoutError).toEqual({
      status: null,
      code: "TIMEOUT",
      message: "Timed out",
      retriable: true,
    });
  });

  it("extracts ServiceError from JSON and non-JSON HTTP responses", async () => {
    const jsonResp = new Response(
      JSON.stringify({ code: "SEPARATION_OF_DUTIES_VIOLATION", message: "Same actor" }),
      { status: 403, headers: { "content-type": "application/json" } },
    );
    expect(await serviceErrorFromResponse(jsonResp)).toEqual({
      status: 403,
      code: "SEPARATION_OF_DUTIES_VIOLATION",
      message: "Same actor",
      retriable: false,
    });

    const textResp = new Response("Bad Gateway", { status: 502, statusText: "Bad Gateway" });
    expect(await serviceErrorFromResponse(textResp)).toEqual({
      status: 502,
      code: "HTTP_502",
      message: "Bad Gateway",
      retriable: true,
    });
  });
});

describe("documentBlobUri", () => {
  it("builds canonical blob URIs for allowed extensions", () => {
    expect(documentBlobUri("t1", SAMPLE_JOB_ID, ".pdf")).toBe(
      `blob://documents/t1/${SAMPLE_JOB_ID}/document.pdf`,
    );
    expect(documentBlobUri("t1", SAMPLE_JOB_ID, ".pptx")).toBe(
      `blob://documents/t1/${SAMPLE_JOB_ID}/document.pptx`,
    );
    expect(documentBlobUri("t1", SAMPLE_JOB_ID, ".xlsx")).toBe(
      `blob://documents/t1/${SAMPLE_JOB_ID}/document.xlsx`,
    );
  });

  it("rejects disallowed extensions", () => {
    for (const badExt of [".docx", ".html", ".exe", "pdf", ".PDF", ""]) {
      expect(() => documentBlobUri("t1", SAMPLE_JOB_ID, badExt)).toThrow();
    }
  });

  it("rejects path traversal and invalid tenantId or jobId segments", () => {
    for (const badTenant of ["../t1", "t1/t2", "t1\\t2", "..", ".", "", "a..b", "t 1"]) {
      expect(() => documentBlobUri(badTenant, SAMPLE_JOB_ID, ".pdf")).toThrow();
    }
    for (const badJob of ["../job", "a/b", "a\\b", "..", ".", "", "job..1"]) {
      expect(() => documentBlobUri("t1", badJob, ".pdf")).toThrow();
    }
  });
});

describe("parseBlobUri", () => {
  it("parses valid document blob URIs back into components", () => {
    expect(parseBlobUri(`blob://documents/t1/${SAMPLE_JOB_ID}/document.pdf`)).toEqual({
      tenantId: "t1",
      jobId: SAMPLE_JOB_ID,
      ext: ".pdf",
    });
    expect(parseBlobUri(`blob://documents/tenant_a/${SAMPLE_JOB_ID}/document.xlsx`)).toEqual({
      tenantId: "tenant_a",
      jobId: SAMPLE_JOB_ID,
      ext: ".xlsx",
    });
  });

  it("rejects wrong schemes, containers, filenames, extensions, traversal, and missing segments", () => {
    const invalidUris = [
      `blob://other/t1/${SAMPLE_JOB_ID}/document.pdf`,
      `azurite://documents/t1/${SAMPLE_JOB_ID}/document.pdf`,
      `https://example.com/documents/t1/${SAMPLE_JOB_ID}/document.pdf`,
      `blob://documents/t1/${SAMPLE_JOB_ID}`,
      "blob://documents/t1",
      `blob://documents/t1/${SAMPLE_JOB_ID}/extra/document.pdf`,
      `blob://documents/t1/${SAMPLE_JOB_ID}/invoice.pdf`,
      `blob://documents/t1/${SAMPLE_JOB_ID}/document.docx`,
      `blob://documents/../${SAMPLE_JOB_ID}/document.pdf`,
      "blob://documents/t1/../document.pdf",
      "",
    ];
    for (const uri of invalidUris) {
      expect(() => parseBlobUri(uri)).toThrow();
    }
  });
});
