import { MoneyStrSchema } from "@starter/schemas/workflows";
import {
  ALLOWED_DOCUMENT_EXTENSIONS,
  type AllowedDocumentExtension,
} from "@starter/service-clients/blob-uri";

export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;
export const MAX_CONTENT_LENGTH_BYTES = MAX_UPLOAD_BYTES + 64 * 1024;

export interface ParsedJobUpload {
  readonly bytes: Uint8Array;
  readonly extension: AllowedDocumentExtension;
  readonly subtotalAmount: string;
  readonly taxAmount: string;
  readonly totalAmount: string;
}

export type UploadParseError =
  | { readonly status: 413; readonly code: "FILE_TOO_LARGE"; readonly message: string }
  | { readonly status: 415; readonly code: "UNSUPPORTED_FILE_TYPE"; readonly message: string }
  | {
      readonly status: 400;
      readonly code: "INVALID_JOB_PAYLOAD";
      readonly message: string;
      readonly issues: readonly string[];
    };

export type UploadParseResult =
  | { readonly ok: true; readonly value: ParsedJobUpload }
  | { readonly ok: false; readonly error: UploadParseError };

export function extractExtension(filename: string): AllowedDocumentExtension | null {
  const dotIdx = filename.lastIndexOf(".");
  if (dotIdx === -1) {
    return null;
  }
  const ext = filename.slice(dotIdx).toLowerCase();
  return (ALLOWED_DOCUMENT_EXTENSIONS as readonly string[]).includes(ext)
    ? (ext as AllowedDocumentExtension)
    : null;
}

export function isContentLengthTooLarge(request: Request): boolean {
  const raw = request.headers.get("content-length");
  if (!raw) {
    return false;
  }
  const parsed = Number.parseInt(raw, 10);
  return Number.isFinite(parsed) && parsed > MAX_CONTENT_LENGTH_BYTES;
}

/** Read the body up to the limit. Returns null, and stops receiving, once it is exceeded. */
async function readBoundedBody(request: Request): Promise<Uint8Array<ArrayBuffer> | null> {
  if (request.body === null) {
    return new Uint8Array(0);
  }
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    total += value.byteLength;
    if (total > MAX_CONTENT_LENGTH_BYTES) {
      await reader.cancel().catch(() => undefined);
      return null;
    }
    chunks.push(value);
  }
  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body;
}

export async function parseJobUpload(request: Request): Promise<UploadParseResult> {
  const tooLarge: UploadParseResult = {
    ok: false,
    error: {
      status: 413,
      code: "FILE_TOO_LARGE",
      message: `Request exceeds maximum upload size of ${MAX_UPLOAD_BYTES} bytes`,
    },
  };
  if (isContentLengthTooLarge(request)) {
    return tooLarge;
  }

  let formData: FormData;
  try {
    // Content-Length can be absent or wrong, so the limit also applies while reading.
    const body = await readBoundedBody(request);
    if (body === null) {
      return tooLarge;
    }
    const contentType = request.headers.get("content-type") ?? "";
    formData = await new Response(body, { headers: { "content-type": contentType } }).formData();
  } catch {
    return {
      ok: false,
      error: {
        status: 400,
        code: "INVALID_JOB_PAYLOAD",
        message: "Expected multipart/form-data payload",
        issues: ["Invalid multipart form body"],
      },
    };
  }

  const file = formData.get("file");
  if (!(file instanceof File)) {
    return {
      ok: false,
      error: {
        status: 400,
        code: "INVALID_JOB_PAYLOAD",
        message: "Missing required file field",
        issues: ["file: required"],
      },
    };
  }

  const extension = extractExtension(file.name);
  if (extension === null) {
    return {
      ok: false,
      error: {
        status: 415,
        code: "UNSUPPORTED_FILE_TYPE",
        message: `Only ${ALLOWED_DOCUMENT_EXTENSIONS.join(", ")} files are supported`,
      },
    };
  }

  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      ok: false,
      error: {
        status: 413,
        code: "FILE_TOO_LARGE",
        message: `File size exceeds maximum of ${MAX_UPLOAD_BYTES} bytes`,
      },
    };
  }

  const issues: string[] = [];
  if (file.size === 0) {
    issues.push("file: must not be empty");
  }

  const subtotalRaw = formData.get("subtotalAmount");
  const taxRaw = formData.get("taxAmount");
  const totalRaw = formData.get("totalAmount");

  const subtotalCheck = MoneyStrSchema.safeParse(
    typeof subtotalRaw === "string" ? subtotalRaw : undefined,
  );
  if (!subtotalCheck.success) {
    issues.push("subtotalAmount: must be a valid decimal string");
  }
  const taxCheck = MoneyStrSchema.safeParse(typeof taxRaw === "string" ? taxRaw : undefined);
  if (!taxCheck.success) {
    issues.push("taxAmount: must be a valid decimal string");
  }
  const totalCheck = MoneyStrSchema.safeParse(typeof totalRaw === "string" ? totalRaw : undefined);
  if (!totalCheck.success) {
    issues.push("totalAmount: must be a valid decimal string");
  }

  if (issues.length > 0 || !subtotalCheck.success || !taxCheck.success || !totalCheck.success) {
    return {
      ok: false,
      error: {
        status: 400,
        code: "INVALID_JOB_PAYLOAD",
        message: "Invalid job submission fields",
        issues,
      },
    };
  }

  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.byteLength > MAX_UPLOAD_BYTES) {
    return {
      ok: false,
      error: {
        status: 413,
        code: "FILE_TOO_LARGE",
        message: `File size exceeds maximum of ${MAX_UPLOAD_BYTES} bytes`,
      },
    };
  }
  if (bytes.byteLength === 0) {
    return {
      ok: false,
      error: {
        status: 400,
        code: "INVALID_JOB_PAYLOAD",
        message: "File must not be empty",
        issues: ["file: must not be empty"],
      },
    };
  }

  return {
    ok: true,
    value: {
      bytes,
      extension,
      subtotalAmount: subtotalCheck.data,
      taxAmount: taxCheck.data,
      totalAmount: totalCheck.data,
    },
  };
}
