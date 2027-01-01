import { describe, expect, it } from "vitest";
import { parseRuntimeEnv } from "../src/runtime-env.ts";

const VALID_ENV: Record<string, string> = {
  AGENT_API_BASE_URL: "http://127.0.0.1:8000",
  DOC_SERVICE_BASE_URL: "http://127.0.0.1:8001",
  AZURE_STORAGE_CONNECTION_STRING: "UseDevelopmentStorage=true",
  INNGEST_DEV: "1",
  INNGEST_BASE_URL: "http://127.0.0.1:8288",
  APP_ENV: "local",
};

describe("parseRuntimeEnv", () => {
  it("parses valid runtime environment and defaults BLOB_CONTAINER to documents", () => {
    const parsed = parseRuntimeEnv(VALID_ENV);
    expect(parsed.AGENT_API_BASE_URL).toBe("http://127.0.0.1:8000");
    expect(parsed.DOC_SERVICE_BASE_URL).toBe("http://127.0.0.1:8001");
    expect(parsed.AZURE_STORAGE_CONNECTION_STRING).toBe("UseDevelopmentStorage=true");
    expect(parsed.BLOB_CONTAINER).toBe("documents");
    expect(parsed.INNGEST_DEV).toBe("1");
    expect(parsed.INNGEST_BASE_URL).toBe("http://127.0.0.1:8288");
    expect(parsed.APP_ENV).toBe("local");
  });

  it("accepts local, staging, and production APP_ENV and rejects dev", () => {
    for (const envName of ["local", "staging", "production"]) {
      expect(parseRuntimeEnv({ ...VALID_ENV, APP_ENV: envName }).APP_ENV).toBe(envName);
    }
    expect(() => parseRuntimeEnv({ ...VALID_ENV, APP_ENV: "dev" })).toThrow();
  });

  it("rejects missing required values", () => {
    for (const key of [
      "AGENT_API_BASE_URL",
      "DOC_SERVICE_BASE_URL",
      "AZURE_STORAGE_CONNECTION_STRING",
      "INNGEST_BASE_URL",
      "APP_ENV",
    ]) {
      const { [key]: _removed, ...incomplete } = VALID_ENV;
      expect(() => parseRuntimeEnv(incomplete)).toThrow();
    }
  });

  it("accepts only 0, 1, or no value for INNGEST_DEV", () => {
    const { INNGEST_DEV: _removed, ...withoutDev } = VALID_ENV;
    expect(parseRuntimeEnv(withoutDev).INNGEST_DEV).toBeUndefined();
    expect(parseRuntimeEnv({ ...VALID_ENV, INNGEST_DEV: "0" }).INNGEST_DEV).toBe("0");
    expect(() => parseRuntimeEnv({ ...VALID_ENV, INNGEST_DEV: "not-a-mode" })).toThrow();
  });

  it("rejects invalid URLs", () => {
    expect(() => parseRuntimeEnv({ ...VALID_ENV, AGENT_API_BASE_URL: "not-a-url" })).toThrow();
    expect(() =>
      parseRuntimeEnv({ ...VALID_ENV, DOC_SERVICE_BASE_URL: "ftp://invalid" }),
    ).toThrow();
    expect(() => parseRuntimeEnv({ ...VALID_ENV, INNGEST_BASE_URL: "not-a-url" })).toThrow();
  });
});
