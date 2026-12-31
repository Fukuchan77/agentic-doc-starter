import { parseRuntimeEnv } from "@starter/config/runtime-env";
import { type AgentApiClient, createAgentApiClient } from "@starter/service-clients/agent-api";
import { type BlobStore, createAzureBlobStore } from "@starter/service-clients/blob-store";
import { createInngestSender, type InngestSender } from "./inngest";

export interface WebServerDeps {
  readonly agentApi: AgentApiClient;
  readonly blobStore: BlobStore;
  readonly inngestSender: InngestSender;
  readonly env: Record<string, string | undefined>;
}

let testOverrideDeps: WebServerDeps | null = null;

export function setServerDepsForTest(deps: WebServerDeps | null): void {
  testOverrideDeps = deps;
}

export function getServerDeps(
  env: Record<string, string | undefined> = process.env,
): WebServerDeps {
  if (testOverrideDeps !== null) {
    return testOverrideDeps;
  }
  const runtime = parseRuntimeEnv(env);
  return {
    agentApi: createAgentApiClient({ baseUrl: runtime.AGENT_API_BASE_URL }),
    blobStore: createAzureBlobStore(
      runtime.AZURE_STORAGE_CONNECTION_STRING,
      runtime.BLOB_CONTAINER,
    ),
    inngestSender: createInngestSender(),
    env,
  };
}
