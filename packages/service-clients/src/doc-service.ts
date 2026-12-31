import type { AllowedDocumentExtension } from "./blob-uri.ts";
import { type CallerContext, contextHeaders } from "./context.ts";
import { type ParseDocumentResponse, ParseDocumentResponseSchema } from "./response-schemas.ts";
import {
  err,
  ok,
  type Result,
  type ServiceError,
  serviceErrorFromNetwork,
  serviceErrorFromResponse,
} from "./result.ts";

export const DEFAULT_PARSE_TIMEOUT_MS = 270_000;

export interface ParseDocumentInput {
  readonly bytes: Uint8Array;
  readonly extension: AllowedDocumentExtension;
}

export interface DocServiceClientOptions {
  readonly baseUrl: string;
  readonly fetchFn?: typeof fetch;
  readonly parseTimeoutMs?: number;
}

export interface DocServiceRequestOptions {
  readonly timeoutMs?: number;
}

export interface DocServiceClient {
  parse(
    ctx: CallerContext,
    input: ParseDocumentInput,
    options?: DocServiceRequestOptions,
  ): Promise<Result<ParseDocumentResponse, ServiceError>>;
}

function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.replace(/\/+$/, "");
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && (error.name === "AbortError" || error.name === "TimeoutError");
}

function contentTypeForExtension(extension: AllowedDocumentExtension): string {
  switch (extension) {
    case ".pdf":
      return "application/pdf";
    case ".pptx":
      return "application/vnd.openxmlformats-officedocument.presentationml.presentation";
    case ".xlsx":
      return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  }
}

export function createDocServiceClient(options: DocServiceClientOptions): DocServiceClient {
  const baseUrl = normalizeBaseUrl(options.baseUrl);
  const fetchFn = options.fetchFn ?? fetch;
  const parseTimeoutMs = options.parseTimeoutMs ?? DEFAULT_PARSE_TIMEOUT_MS;

  return {
    async parse(ctx, input, reqOptions) {
      const controller = new AbortController();
      const timeoutMs = reqOptions?.timeoutMs ?? parseTimeoutMs;
      const timer = setTimeout(() => controller.abort(), timeoutMs);

      const formData = new FormData();
      const copy = new Uint8Array(input.bytes);
      const blob = new Blob([copy], { type: contentTypeForExtension(input.extension) });
      formData.set("file", blob, `document${input.extension}`);

      try {
        const response = await fetchFn(`${baseUrl}/api/v1/parse`, {
          method: "POST",
          headers: contextHeaders(ctx),
          body: formData,
          signal: controller.signal,
        });

        if (!response.ok) {
          return err(await serviceErrorFromResponse(response));
        }

        let payload: unknown;
        try {
          payload = await response.json();
        } catch (error: unknown) {
          return err({
            status: response.status,
            code: "INVALID_RESPONSE",
            message: error instanceof Error ? error.message : "Failed to parse JSON response",
            retriable: false,
          });
        }

        const parsed = ParseDocumentResponseSchema.safeParse(payload);
        if (!parsed.success) {
          return err({
            status: response.status,
            code: "INVALID_RESPONSE",
            message: `Response failed schema validation: ${parsed.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; ")}`,
            retriable: false,
          });
        }

        return ok(parsed.data);
      } catch (error: unknown) {
        if (controller.signal.aborted || isAbortError(error)) {
          return err(serviceErrorFromNetwork(error, "TIMEOUT"));
        }
        return err(serviceErrorFromNetwork(error));
      } finally {
        clearTimeout(timer);
      }
    },
  };
}
