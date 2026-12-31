import type { components } from "@starter/schemas/generated/api-service";
import type { z } from "zod";
import { type CallerContext, contextHeaders } from "./context.ts";
import {
  type ApprovalDecisionResponse,
  ApprovalDecisionResponseSchema,
  type CommitResponse,
  CommitResponseSchema,
  type DocumentProposal,
  DocumentProposalSchema,
  type JobLedgerResponse,
  JobLedgerResponseSchema,
  type JobStatusResponse,
  JobStatusResponseSchema,
  type PendingApproval,
  PendingApprovalsResponseSchema,
  type RegisterJobResponse,
  RegisterJobResponseSchema,
} from "./response-schemas.ts";
import {
  err,
  ok,
  type Result,
  type ServiceError,
  serviceErrorFromNetwork,
  serviceErrorFromResponse,
} from "./result.ts";

export const DEFAULT_AGENT_TIMEOUT_MS = 10_000;
export const DEFAULT_ANALYZE_TIMEOUT_MS = 270_000;

export type RegisterJobRequest = components["schemas"]["RegisterJobRequest"];
export type StatusUpdateRequest = components["schemas"]["StatusUpdateRequest"];
export type AnalyzeDocumentRequest = components["schemas"]["AnalyzeDocumentRequest"];
export type ApprovalDecisionRequest = components["schemas"]["ApprovalDecisionRequest"];

export interface AgentApiClientOptions {
  readonly baseUrl: string;
  readonly fetchFn?: typeof fetch;
  readonly defaultTimeoutMs?: number;
  readonly analyzeTimeoutMs?: number;
}

export interface RequestOptions {
  readonly timeoutMs?: number;
}

export interface AgentApiClient {
  registerJob(
    ctx: CallerContext,
    payload: RegisterJobRequest,
    idempotencyKey: string,
    options?: RequestOptions,
  ): Promise<Result<RegisterJobResponse, ServiceError>>;
  markDispatched(
    ctx: CallerContext,
    jobId: string,
    options?: RequestOptions,
  ): Promise<Result<void, ServiceError>>;
  getJob(
    ctx: CallerContext,
    jobId: string,
    options?: RequestOptions,
  ): Promise<Result<JobStatusResponse, ServiceError>>;
  updateStatus(
    ctx: CallerContext,
    jobId: string,
    payload: StatusUpdateRequest,
    options?: RequestOptions,
  ): Promise<Result<JobStatusResponse, ServiceError>>;
  analyze(
    ctx: CallerContext,
    payload: AnalyzeDocumentRequest,
    options?: RequestOptions,
  ): Promise<Result<DocumentProposal, ServiceError>>;
  decide(
    ctx: CallerContext,
    payload: ApprovalDecisionRequest,
    options?: RequestOptions,
  ): Promise<Result<ApprovalDecisionResponse, ServiceError>>;
  listPending(
    ctx: CallerContext,
    options?: RequestOptions,
  ): Promise<Result<PendingApproval[], ServiceError>>;
  getLedger(
    ctx: CallerContext,
    jobId: string,
    options?: RequestOptions,
  ): Promise<Result<JobLedgerResponse, ServiceError>>;
  commit(
    ctx: CallerContext,
    jobId: string,
    options?: RequestOptions,
  ): Promise<Result<CommitResponse, ServiceError>>;
}

function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.replace(/\/+$/, "");
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && (error.name === "AbortError" || error.name === "TimeoutError");
}

function sanitizeDecisionPayload(payload: ApprovalDecisionRequest): ApprovalDecisionRequest {
  const body: ApprovalDecisionRequest = {
    job_id: payload.job_id,
    tenant_id: payload.tenant_id,
    decision: payload.decision,
    approval_token: payload.approval_token,
  };
  if (payload.comment !== undefined) {
    body.comment = payload.comment;
  }
  return body;
}

export function createAgentApiClient(options: AgentApiClientOptions): AgentApiClient {
  const baseUrl = normalizeBaseUrl(options.baseUrl);
  const fetchFn = options.fetchFn ?? fetch;
  const defaultTimeoutMs = options.defaultTimeoutMs ?? DEFAULT_AGENT_TIMEOUT_MS;
  const analyzeTimeoutMs = options.analyzeTimeoutMs ?? DEFAULT_ANALYZE_TIMEOUT_MS;

  async function sendRequest(
    ctx: CallerContext,
    method: string,
    path: string,
    init: {
      readonly body?: unknown;
      readonly extraHeaders?: Record<string, string>;
      readonly timeoutMs?: number | undefined;
    } = {},
  ): Promise<Result<Response, ServiceError>> {
    const controller = new AbortController();
    const timeoutMs = init.timeoutMs ?? defaultTimeoutMs;
    const timer = setTimeout(() => controller.abort(), timeoutMs);

    const headers: Record<string, string> = {
      ...contextHeaders(ctx),
      ...init.extraHeaders,
    };

    const requestInit: RequestInit = {
      method,
      headers,
      signal: controller.signal,
    };

    if (init.body !== undefined) {
      headers["Content-Type"] = "application/json";
      requestInit.body = JSON.stringify(init.body);
    }

    try {
      const response = await fetchFn(`${baseUrl}${path}`, requestInit);
      if (!response.ok) {
        return err(await serviceErrorFromResponse(response));
      }
      return ok(response);
    } catch (error: unknown) {
      if (controller.signal.aborted || isAbortError(error)) {
        return err(serviceErrorFromNetwork(error, "TIMEOUT"));
      }
      return err(serviceErrorFromNetwork(error));
    } finally {
      clearTimeout(timer);
    }
  }

  async function requestJson<T>(
    ctx: CallerContext,
    method: string,
    path: string,
    schema: z.ZodType<T>,
    init: {
      readonly body?: unknown;
      readonly extraHeaders?: Record<string, string>;
      readonly timeoutMs?: number | undefined;
    } = {},
  ): Promise<Result<T, ServiceError>> {
    const responseResult = await sendRequest(ctx, method, path, init);
    if (!responseResult.ok) {
      return responseResult;
    }

    const response = responseResult.value;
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

    const parsed = schema.safeParse(payload);
    if (!parsed.success) {
      return err({
        status: response.status,
        code: "INVALID_RESPONSE",
        message: `Response failed schema validation: ${parsed.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; ")}`,
        retriable: false,
      });
    }

    return ok(parsed.data);
  }

  return {
    registerJob(ctx, payload, idempotencyKey, reqOptions) {
      return requestJson(ctx, "POST", "/api/v1/jobs", RegisterJobResponseSchema, {
        body: payload,
        extraHeaders: { "Idempotency-Key": idempotencyKey },
        timeoutMs: reqOptions?.timeoutMs,
      });
    },

    async markDispatched(ctx, jobId, reqOptions) {
      const result = await sendRequest(
        ctx,
        "POST",
        `/api/v1/jobs/${encodeURIComponent(jobId)}/dispatched`,
        { timeoutMs: reqOptions?.timeoutMs },
      );
      if (!result.ok) {
        return result;
      }
      return ok(undefined);
    },

    getJob(ctx, jobId, reqOptions) {
      return requestJson(
        ctx,
        "GET",
        `/api/v1/jobs/${encodeURIComponent(jobId)}`,
        JobStatusResponseSchema,
        { timeoutMs: reqOptions?.timeoutMs },
      );
    },

    updateStatus(ctx, jobId, payload, reqOptions) {
      return requestJson(
        ctx,
        "POST",
        `/api/v1/jobs/${encodeURIComponent(jobId)}/status`,
        JobStatusResponseSchema,
        { body: payload, timeoutMs: reqOptions?.timeoutMs },
      );
    },

    analyze(ctx, payload, reqOptions) {
      return requestJson(ctx, "POST", "/api/v1/proposals/analyze", DocumentProposalSchema, {
        body: payload,
        timeoutMs: reqOptions?.timeoutMs ?? analyzeTimeoutMs,
      });
    },

    decide(ctx, payload, reqOptions) {
      return requestJson(ctx, "POST", "/api/v1/approvals/decide", ApprovalDecisionResponseSchema, {
        body: sanitizeDecisionPayload(payload),
        timeoutMs: reqOptions?.timeoutMs,
      });
    },

    listPending(ctx, reqOptions) {
      return requestJson(ctx, "GET", "/api/v1/approvals/pending", PendingApprovalsResponseSchema, {
        timeoutMs: reqOptions?.timeoutMs,
      });
    },

    getLedger(ctx, jobId, reqOptions) {
      return requestJson(
        ctx,
        "GET",
        `/api/v1/jobs/${encodeURIComponent(jobId)}/ledger`,
        JobLedgerResponseSchema,
        { timeoutMs: reqOptions?.timeoutMs },
      );
    },

    commit(ctx, jobId, reqOptions) {
      return requestJson(
        ctx,
        "POST",
        `/api/v1/jobs/${encodeURIComponent(jobId)}/commit`,
        CommitResponseSchema,
        { timeoutMs: reqOptions?.timeoutMs },
      );
    },
  };
}
