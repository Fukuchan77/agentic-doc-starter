import { spawn } from "node:child_process";
import { once } from "node:events";
import { networkInterfaces } from "node:os";
import { createDocServiceClient } from "@starter/service-clients/doc-service";
import { describe, expect, it } from "vitest";
import vitestConfig from "../../vitest.config.ts";
import { makePdf } from "./fixtures/make-pdf.ts";
import { createFaultInjectingFetch, startServices } from "./harness.ts";

/** Non-loopback IPv4 addresses of this host. */
function externalAddresses(): string[] {
  return Object.values(networkInterfaces())
    .flatMap((infos) => infos ?? [])
    .filter((info) => info.family === "IPv4" && !info.internal)
    .map((info) => info.address);
}

describe("integration harness", () => {
  it("shuffles test order and gives hooks longer than the 60 second READY wait", () => {
    const projects = (vitestConfig.test?.projects ?? []) as Array<{
      test: { name: string; sequence?: { shuffle?: unknown }; hookTimeout?: number };
    }>;
    expect(projects.map((project) => project.test.name)).toEqual(["unit", "integration"]);
    for (const project of projects) {
      expect(project.test.sequence?.shuffle).toBe(true);
    }
    expect(projects[1]?.test.hookTimeout).toBeGreaterThan(60_000);
  });

  it("generates valid PDF bytes starting with %PDF- for 1..3 pages", () => {
    const pdf1 = makePdf({ pages: 1, text: "Hello invoice 1000" });
    expect(Buffer.from(pdf1.slice(0, 5)).toString("ascii")).toBe("%PDF-");

    const pdf3 = makePdf({ pages: 3, text: "Multi page invoice" });
    const text3 = Buffer.from(pdf3).toString("ascii");
    expect(text3).toContain("/Count 3");
    expect(text3).toContain("Multi page invoice");
  });

  it("injects 5xx faults only the configured number of times", async () => {
    let realCalls = 0;
    const baseFetch: typeof fetch = async () => {
      realCalls += 1;
      return new Response("ok", { status: 200 });
    };
    const wrapped = createFaultInjectingFetch(
      [{ pathContains: "/analyze", status: 503, remaining: 2 }],
      baseFetch,
    );

    expect((await wrapped("http://127.0.0.1:8000/api/v1/proposals/analyze")).status).toBe(503);
    expect((await wrapped("http://127.0.0.1:8000/api/v1/proposals/analyze")).status).toBe(503);
    expect((await wrapped("http://127.0.0.1:8000/api/v1/proposals/analyze")).status).toBe(200);
    expect(realCalls).toBe(1);
  });

  it("stops the service that started when the other one fails to start", async () => {
    const proc = spawn(process.execPath, ["-e", "setInterval(() => {}, 1000)"]);
    const exited = once(proc, "exit");
    try {
      await expect(
        startServices(async (serviceDir) => {
          if (serviceDir === "services/doc") {
            throw new Error("doc failed to start");
          }
          return { proc, url: "http://127.0.0.1:1" };
        }),
      ).rejects.toThrow("doc failed to start");
      expect(proc.signalCode).toBe("SIGTERM");
    } finally {
      proc.kill("SIGKILL");
      await exited;
    }
  });

  it("starts both services on loopback and stops them cleanly", async () => {
    const services = await startServices();
    expect(services.agentApiUrl.startsWith("http://127.0.0.1:")).toBe(true);
    expect(services.docServiceUrl.startsWith("http://127.0.0.1:")).toBe(true);

    const apiHealth = await fetch(`${services.agentApiUrl}/health`);
    const docHealth = await fetch(`${services.docServiceUrl}/health`);
    expect(apiHealth.status).toBe(200);
    expect(docHealth.status).toBe(200);

    // Nothing may answer on the host's network addresses.
    for (const base of [services.agentApiUrl, services.docServiceUrl]) {
      for (const address of externalAddresses()) {
        await expect(
          fetch(`${base.replace("127.0.0.1", address)}/health`, {
            signal: AbortSignal.timeout(2000),
          }),
        ).rejects.toThrow();
      }
    }

    // The generated PDF must read back with the same pages and text.
    const parsed = await createDocServiceClient({ baseUrl: services.docServiceUrl }).parse(
      { tenantId: "tenant-it-harness", actorId: "requester-1", roles: ["workflow"] },
      { bytes: makePdf({ pages: 3, text: "Multi page invoice" }), extension: ".pdf" },
    );
    expect(parsed.ok).toBe(true);
    if (parsed.ok) {
      expect(parsed.value.chunks.map((chunk) => chunk.text)).toEqual([
        "Multi page invoice",
        "Multi page invoice page 2",
        "Multi page invoice page 3",
      ]);
    }

    await services.stopServices();

    await expect(fetch(`${services.agentApiUrl}/health`)).rejects.toThrow();
    await expect(fetch(`${services.docServiceUrl}/health`)).rejects.toThrow();
  });
});
