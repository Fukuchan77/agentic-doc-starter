export const DOCUMENTS_CONTAINER = "documents";

export const BLOB_URI_PREFIX = `blob://${DOCUMENTS_CONTAINER}/`;

export const ALLOWED_DOCUMENT_EXTENSIONS = [".pdf", ".pptx", ".xlsx"] as const;

export type AllowedDocumentExtension = (typeof ALLOWED_DOCUMENT_EXTENSIONS)[number];

export interface ParsedBlobUri {
  readonly tenantId: string;
  readonly jobId: string;
  readonly ext: AllowedDocumentExtension;
}

const SAFE_SEGMENT_PATTERN = /^[A-Za-z0-9_.@-]{1,128}$/;

function assertSafeSegment(value: string, label: string): void {
  if (
    value.length === 0 ||
    value === "." ||
    value === ".." ||
    value.includes("..") ||
    value.includes("/") ||
    value.includes("\\") ||
    !SAFE_SEGMENT_PATTERN.test(value)
  ) {
    throw new Error(`Invalid ${label} segment for blob URI`);
  }
}

function assertAllowedExtension(ext: string): asserts ext is AllowedDocumentExtension {
  if (!(ALLOWED_DOCUMENT_EXTENSIONS as readonly string[]).includes(ext)) {
    throw new Error(`Disallowed document extension: ${ext}`);
  }
}

export function documentBlobUri(tenantId: string, jobId: string, ext: string): string {
  assertSafeSegment(tenantId, "tenantId");
  assertSafeSegment(jobId, "jobId");
  assertAllowedExtension(ext);
  return `${BLOB_URI_PREFIX}${tenantId}/${jobId}/document${ext}`;
}

export function parseBlobUri(uri: string): ParsedBlobUri {
  if (!uri.startsWith(BLOB_URI_PREFIX)) {
    throw new Error(`Blob URI must start with ${BLOB_URI_PREFIX}`);
  }

  const remainder = uri.slice(BLOB_URI_PREFIX.length);
  const segments = remainder.split("/");
  if (segments.length !== 3) {
    throw new Error("Blob URI must have format blob://documents/{tenantId}/{jobId}/document{ext}");
  }

  const tenantId = segments[0];
  const jobId = segments[1];
  const filename = segments[2];
  if (tenantId === undefined || jobId === undefined || filename === undefined) {
    throw new Error("Blob URI is missing required path segments");
  }

  assertSafeSegment(tenantId, "tenantId");
  assertSafeSegment(jobId, "jobId");

  if (!filename.startsWith("document")) {
    throw new Error("Blob URI filename must be document{ext}");
  }

  const ext = filename.slice("document".length);
  assertAllowedExtension(ext);

  return { tenantId, jobId, ext };
}
