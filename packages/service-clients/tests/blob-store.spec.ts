import { describe, expect, it } from "vitest";
import {
  BlobNotFoundError,
  createInMemoryBlobStore,
  resolveAzureBlobLocation,
} from "../src/blob-store.ts";
import { documentBlobUri } from "../src/blob-uri.ts";

const SAMPLE_JOB_ID = "11111111-1111-4111-8111-111111111111";

describe("createInMemoryBlobStore", () => {
  it("stores and retrieves bytes by document blob URI", async () => {
    const store = createInMemoryBlobStore();
    const uri = documentBlobUri("t1", SAMPLE_JOB_ID, ".pdf");
    const payload = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d]);

    await store.put(uri, payload);
    const retrieved = await store.get(uri);

    expect(retrieved).toEqual(payload);
    // Mutating the input or returned array does not corrupt stored bytes.
    payload[0] = 0x00;
    expect((await store.get(uri))[0]).toBe(0x25);
  });

  it("throws BlobNotFoundError when retrieving a missing URI", async () => {
    const store = createInMemoryBlobStore();
    const missingUri = documentBlobUri("t1", SAMPLE_JOB_ID, ".pdf");

    await expect(store.get(missingUri)).rejects.toBeInstanceOf(BlobNotFoundError);
  });

  it("rejects invalid URIs on put and get", async () => {
    const store = createInMemoryBlobStore();

    await expect(store.put("https://example.com/file.pdf", new Uint8Array([1]))).rejects.toThrow();
    await expect(store.get("blob://other/t1/job/document.pdf")).rejects.toThrow();
  });
});

describe("resolveAzureBlobLocation", () => {
  it("maps a blob URI to the documents container and tenant/job/document{ext} blob name", () => {
    const uri = documentBlobUri("t1", SAMPLE_JOB_ID, ".pptx");
    expect(resolveAzureBlobLocation(uri)).toEqual({
      containerName: "documents",
      blobName: `t1/${SAMPLE_JOB_ID}/document.pptx`,
    });
  });

  it("supports an explicit container name override", () => {
    const uri = documentBlobUri("tenant-b", SAMPLE_JOB_ID, ".xlsx");
    expect(resolveAzureBlobLocation(uri, "custom-docs")).toEqual({
      containerName: "custom-docs",
      blobName: `tenant-b/${SAMPLE_JOB_ID}/document.xlsx`,
    });
  });

  it("rejects invalid blob URIs", () => {
    expect(() => resolveAzureBlobLocation("azurite://documents/t1/job/document.pdf")).toThrow();
  });
});
