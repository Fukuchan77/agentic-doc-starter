import { parseRuntimeEnv } from "@starter/config/runtime-env";
import type { JobRequestedEvent } from "@starter/schemas/workflows";
import { type AgentApiClient, createAgentApiClient } from "@starter/service-clients/agent-api";
import { type BlobStore, createAzureBlobStore } from "@starter/service-clients/blob-store";
import type { CallerContext } from "@starter/service-clients/context";
import {
  createDocServiceClient,
  type DocServiceClient,
} from "@starter/service-clients/doc-service";

export interface WorkflowDeps {
  readonly agentApi: AgentApiClient;
  readonly docService: DocServiceClient;
  readonly blobStore: BlobStore;
  readonly now: () => Date;
}

export function workflowContext(
  event: Pick<JobRequestedEvent, "tenantId" | "requesterId">,
): CallerContext {
  return {
    tenantId: event.tenantId,
    actorId: event.requesterId,
    roles: ["workflow"],
  };
}

export function createWorkflowDeps(
  env: Record<string, string | undefined> = process.env,
): WorkflowDeps {
  const runtime = parseRuntimeEnv(env);
  return {
    agentApi: createAgentApiClient({ baseUrl: runtime.AGENT_API_BASE_URL }),
    docService: createDocServiceClient({ baseUrl: runtime.DOC_SERVICE_BASE_URL }),
    blobStore: createAzureBlobStore(
      runtime.AZURE_STORAGE_CONNECTION_STRING,
      runtime.BLOB_CONTAINER,
    ),
    now: () => new Date(),
  };
}
