import { describe, expect, it } from "vitest";
import {
  extractExtension,
  MAX_CONTENT_LENGTH_BYTES,
  MAX_UPLOAD_BYTES,
  parseJobUpload,
} from "@/lib/upload";

function makeFormRequest(
  fields: {
    file?: File;
    subtotalAmount?: string;
    taxAmount?: string;
    totalAmount?: string;
  },
  extraHeaders: Record<string, string> = {},
): Request {
  const formData = new FormData();
  if (fields.file) {
    formData.set("file", fields.file);
  }
  if (fields.subtotalAmount !== undefined) {
    formData.set("subtotalAmount", fields.subtotalAmount);
  }
  if (fields.taxAmount !== undefined) {
    formData.set("taxAmount", fields.taxAmount);
  }
  if (fields.totalAmount !== undefined) {
    formData.set("totalAmount", fields.totalAmount);
  }
  return new Request("http://127.0.0.1:3000/api/jobs", {
    method: "POST",
    headers: extraHeaders,
    body: formData,
  });
}

describe("parseJobUpload", () => {
  it("limits uploads to 20 MiB plus 64 KiB of multipart overhead", () => {
    expect(MAX_UPLOAD_BYTES).toBe(20_971_520);
    expect(MAX_CONTENT_LENGTH_BYTES).toBe(20_971_520 + 65_536);
  });

  it("allows .pdf, .pptx, .xlsx and rejects other extensions", () => {
    expect(extractExtension("invoice.PDF")).toBe(".pdf");
    expect(extractExtension("deck.pptx")).toBe(".pptx");
    expect(extractExtension("sheet.xlsx")).toBe(".xlsx");
    expect(extractExtension("noext")).toBeNull();
    expect(extractExtension("doc.docx")).toBeNull();
    expect(extractExtension("data.csv")).toBeNull();
    expect(extractExtension("page.html")).toBeNull();
    expect(extractExtension("run.exe")).toBeNull();
  });

  it("rejects oversized Content-Length before reading body", async () => {
    const req = new Request("http://127.0.0.1:3000/api/jobs", {
      method: "POST",
      headers: { "content-length": String(MAX_CONTENT_LENGTH_BYTES + 1) },
    });
    const result = await parseJobUpload(req);
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.status).toBe(413);
      expect(result.error.code).toBe("FILE_TOO_LARGE");
    }
  });

  it("stops reading an oversized body that has no Content-Length", async () => {
    const chunk = new Uint8Array(1024 * 1024);
    let pulled = 0;
    let cancelled = false;
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (pulled === 60) {
          controller.close();
          return;
        }
        pulled += 1;
        controller.enqueue(chunk);
      },
      cancel() {
        cancelled = true;
      },
    });
    const init: RequestInit & { duplex: "half" } = {
      method: "POST",
      headers: { "content-type": "multipart/form-data; boundary=b" },
      body,
      duplex: "half",
    };
    const request = new Request("http://127.0.0.1:3000/api/jobs", init);
    expect(request.headers.get("content-length")).toBeNull();

    const result = await parseJobUpload(request);

    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.status).toBe(413);
      expect(result.error.code).toBe("FILE_TOO_LARGE");
    }
    expect(cancelled).toBe(true);
    // The limit falls inside the 21st chunk; streams may buffer a few more.
    expect(pulled).toBeGreaterThanOrEqual(21);
    expect(pulled).toBeLessThanOrEqual(24);
  });

  it("accepts valid 20 MiB PDF and rejects 20 MiB + 1 byte", async () => {
    const exact = new File([new Uint8Array(MAX_UPLOAD_BYTES)], "ok.pdf", {
      type: "application/pdf",
    });
    const okRes = await parseJobUpload(
      makeFormRequest({
        file: exact,
        subtotalAmount: "100000",
        taxAmount: "10000",
        totalAmount: "110000",
      }),
    );
    expect(okRes.ok).toBe(true);

    const tooBig = new File([new Uint8Array(MAX_UPLOAD_BYTES + 1)], "big.pdf", {
      type: "application/pdf",
    });
    const bigRes = await parseJobUpload(
      makeFormRequest({
        file: tooBig,
        subtotalAmount: "100000",
        taxAmount: "10000",
        totalAmount: "110000",
      }),
    );
    expect(bigRes.ok).toBe(false);
    if (!bigRes.ok) {
      expect(bigRes.error.status).toBe(413);
    }
  });

  it("rejects unsupported extension with 415", async () => {
    const res = await parseJobUpload(
      makeFormRequest({
        file: new File([new Uint8Array([1])], "notes.html", { type: "text/html" }),
        subtotalAmount: "10",
        taxAmount: "1",
        totalAmount: "11",
      }),
    );
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.error.status).toBe(415);
      expect(res.error.code).toBe("UNSUPPORTED_FILE_TYPE");
    }
  });

  it("rejects empty file, missing file, and invalid money strings with 400", async () => {
    const missingFile = await parseJobUpload(
      makeFormRequest({ subtotalAmount: "10", taxAmount: "1", totalAmount: "11" }),
    );
    expect(missingFile.ok).toBe(false);
    if (!missingFile.ok && missingFile.error.status === 400) {
      expect(missingFile.error.issues.length).toBeGreaterThan(0);
    }

    const badMoney = await parseJobUpload(
      makeFormRequest({
        file: new File([], "empty.pdf", { type: "application/pdf" }),
        subtotalAmount: "1e3",
        taxAmount: "1,000",
      }),
    );
    expect(badMoney.ok).toBe(false);
    if (!badMoney.ok && badMoney.error.status === 400) {
      expect(badMoney.error.issues.length).toBe(4);
    }

    const badBody = await parseJobUpload(
      new Request("http://127.0.0.1:3000/api/jobs", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{}",
      }),
    );
    expect(badBody.ok).toBe(false);
    if (!badBody.ok) {
      expect(badBody.error.status).toBe(400);
    }
  });
});
