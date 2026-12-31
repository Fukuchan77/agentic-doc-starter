import { z } from "zod";

export interface ServiceError {
  readonly status: number | null;
  readonly code: string;
  readonly message: string;
  readonly retriable: boolean;
}

export type Result<T, E = ServiceError> =
  { readonly ok: true; readonly value: T } | { readonly ok: false; readonly error: E };

export function ok<T>(value: T): Result<T, never> {
  return { ok: true, value };
}

export function err<E>(error: E): Result<never, E> {
  return { ok: false, error };
}

export function isRetriableStatus(status: number): boolean {
  return status >= 500;
}

export function serviceErrorFromStatus(
  status: number,
  code: string,
  message: string,
): ServiceError {
  return {
    status,
    code,
    message,
    retriable: isRetriableStatus(status),
  };
}

export function serviceErrorFromNetwork(error: unknown, code = "NETWORK_ERROR"): ServiceError {
  const message = error instanceof Error ? error.message : String(error);
  return {
    status: null,
    code,
    message,
    retriable: true,
  };
}

const ErrorPayloadSchema = z.object({
  code: z.string().min(1).optional(),
  message: z.string().optional(),
});

export async function serviceErrorFromResponse(response: Response): Promise<ServiceError> {
  const fallbackCode = `HTTP_${response.status}`;
  const fallbackMessage = response.statusText || "Request failed";

  let rawBody: string;
  try {
    rawBody = await response.text();
  } catch {
    return serviceErrorFromStatus(response.status, fallbackCode, fallbackMessage);
  }

  if (rawBody.length === 0) {
    return serviceErrorFromStatus(response.status, fallbackCode, fallbackMessage);
  }

  try {
    const parsedJson: unknown = JSON.parse(rawBody);
    const parsed = ErrorPayloadSchema.safeParse(parsedJson);
    if (parsed.success) {
      return serviceErrorFromStatus(
        response.status,
        parsed.data.code ?? fallbackCode,
        parsed.data.message ?? fallbackMessage,
      );
    }
  } catch {
    // Non-JSON error body falls back to HTTP status metadata.
  }

  return serviceErrorFromStatus(response.status, fallbackCode, fallbackMessage);
}

/**
 * Read a 2xx body and validate it. A body that cannot be received rejects, so that the caller
 * classifies it as a timeout or network failure (retriable). A body that arrives but is not
 * what the contract says is INVALID_RESPONSE (not retriable).
 */
export async function readJsonResponse<T>(
  response: Response,
  schema: z.ZodType<T>,
): Promise<Result<T>> {
  const text = await response.text();
  const invalid = (message: string) =>
    err({ status: response.status, code: "INVALID_RESPONSE", message, retriable: false });

  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch (error: unknown) {
    return invalid(error instanceof Error ? error.message : "Failed to parse JSON response");
  }

  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    const issues = parsed.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; ");
    return invalid(`Response failed schema validation: ${issues}`);
  }
  return ok(parsed.data);
}
