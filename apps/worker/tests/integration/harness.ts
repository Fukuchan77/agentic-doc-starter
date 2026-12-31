import { type ChildProcess, spawn } from "node:child_process";
import path from "node:path";
import { createAgentApiClient } from "@starter/service-clients/agent-api";
import { createInMemoryBlobStore } from "@starter/service-clients/blob-store";
import { createDocServiceClient } from "@starter/service-clients/doc-service";
import type { WorkflowDeps } from "../../src/deps.ts";

const REPO_ROOT = path.resolve(import.meta.dirname, "../../../..");
const READY_TIMEOUT_MS = 60_000;

export interface StartedServices {
  readonly agentApiUrl: string;
  readonly docServiceUrl: string;
  stopServices(): Promise<void>;
}

export interface FaultRule {
  readonly pathContains: string;
  readonly status: number;
  remaining: number;
}

export function createFaultInjectingFetch(
  rules: FaultRule[],
  baseFetch: typeof fetch = fetch,
): typeof fetch {
  return async (input, init) => {
    const url =
      typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    for (const rule of rules) {
      if (rule.remaining > 0 && url.includes(rule.pathContains)) {
        rule.remaining -= 1;
        return new Response(
          JSON.stringify({ code: "INJECTED_FAULT", message: `Injected HTTP ${rule.status}` }),
          {
            status: rule.status,
            headers: { "Content-Type": "application/json" },
          },
        );
      }
    }
    return baseFetch(input, init);
  };
}

function cleanServiceEnv(): NodeJS.ProcessEnv {
  return {
    ...process.env,
    HF_HUB_OFFLINE: "1",
    HTTP_PROXY: "",
    HTTPS_PROXY: "",
    ALL_PROXY: "",
    NO_PROXY: "127.0.0.1,localhost",
    http_proxy: "",
    https_proxy: "",
    all_proxy: "",
    no_proxy: "127.0.0.1,localhost",
  };
}

interface SpawnedServer {
  readonly proc: ChildProcess;
  readonly url: string;
}

function spawnIntegrationServer(serviceDir: string): Promise<SpawnedServer> {
  return new Promise((resolve, reject) => {
    const proc = spawn(
      "uv",
      [
        "run",
        "--directory",
        path.join(REPO_ROOT, serviceDir),
        "python",
        "-m",
        "tests.support.integration_server",
      ],
      {
        env: cleanServiceEnv(),
        stdio: ["ignore", "pipe", "pipe"],
      },
    );

    let buffer = "";
    let stderrBuf = "";
    let settled = false;

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        proc.kill("SIGKILL");
        reject(new Error(`Timed out waiting for READY from ${serviceDir}: ${stderrBuf}`));
      }
    }, READY_TIMEOUT_MS);

    proc.stdout.on("data", (chunk: Buffer) => {
      buffer += chunk.toString("utf8");
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        const match = /^READY (\d+)$/.exec(line.trim());
        if (match && !settled) {
          settled = true;
          clearTimeout(timer);
          resolve({ proc, url: `http://127.0.0.1:${match[1]}` });
        }
      }
    });

    proc.stderr.on("data", (chunk: Buffer) => {
      stderrBuf += chunk.toString("utf8");
    });

    proc.on("error", (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    });

    proc.on("exit", (code) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`${serviceDir} exited with code ${code}: ${stderrBuf}`));
      }
    });
  });
}

function stopProcess(proc: ChildProcess): Promise<void> {
  if (proc.exitCode !== null || proc.killed) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      proc.kill("SIGKILL");
    }, 3000);
    proc.once("exit", () => {
      clearTimeout(timer);
      resolve();
    });
    proc.kill("SIGTERM");
  });
}

export async function startServices(
  spawnServer: (serviceDir: string) => Promise<SpawnedServer> = spawnIntegrationServer,
): Promise<StartedServices> {
  const starting = [spawnServer("services/api"), spawnServer("services/doc")] as const;
  const [api, doc] = await Promise.all(starting).catch(async (error: unknown) => {
    // Do not leave the service that did start running.
    for (const result of await Promise.allSettled(starting)) {
      if (result.status === "fulfilled") {
        await stopProcess(result.value.proc);
      }
    }
    throw error;
  });

  return {
    agentApiUrl: api.url,
    docServiceUrl: doc.url,
    async stopServices(): Promise<void> {
      await Promise.all([stopProcess(api.proc), stopProcess(doc.proc)]);
    },
  };
}

/**
 * Clock value just past the 7-day approval deadline. The Agent API stamps `awaiting_since`
 * with its own real clock, so tests must move time relative to now, not to a fixed date.
 */
export function justAfterApprovalDeadline(): Date {
  return new Date(Date.now() + 7 * 24 * 60 * 60 * 1000 + 1000);
}

export interface CreateTestDepsOptions {
  readonly agentApiUrl: string;
  readonly docServiceUrl: string;
  readonly faultRules?: FaultRule[];
  readonly now?: () => Date;
}

export function createTestDeps(options: CreateTestDepsOptions): WorkflowDeps {
  const fetchFn = options.faultRules ? createFaultInjectingFetch(options.faultRules) : fetch;
  return {
    agentApi: createAgentApiClient({ baseUrl: options.agentApiUrl, fetchFn }),
    docService: createDocServiceClient({ baseUrl: options.docServiceUrl, fetchFn }),
    blobStore: createInMemoryBlobStore(),
    now: options.now ?? (() => new Date("2026-01-01T00:00:00.000Z")),
  };
}
