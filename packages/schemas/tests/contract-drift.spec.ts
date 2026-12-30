import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { JobRequestedEventSchema, MoneyStrSchema } from "../src/workflows.ts";

describe("schema & contract discipline", () => {
  it("validates string-serialized decimal money without float drift", () => {
    expect(MoneyStrSchema.safeParse("128500.00").success).toBe(true);
    expect(MoneyStrSchema.safeParse("128,500").success).toBe(false);
  });

  it("validates engine-independent workflow events", () => {
    const parsed = JobRequestedEventSchema.safeParse({
      jobId: "11111111-1111-4111-8111-111111111111",
      tenantId: "tenant-local",
      requesterId: "operator-1",
      documentBlobUri: "azurite://documents/sample.pdf",
      documentSha256: "a".repeat(64),
    });
    expect(parsed.success).toBe(true);
  });

  it("validates generated OpenAPI snapshot when present", () => {
    const snapshotPath = resolve(
      import.meta.dirname,
      "../src/generated/api-service.openapi.snapshot.json",
    );
    if (!existsSync(snapshotPath)) {
      return;
    }
    const spec = JSON.parse(readFileSync(snapshotPath, "utf-8")) as {
      openapi?: string;
      paths?: Record<string, unknown>;
    };
    expect(spec.openapi).toMatch(/^3\.1\./);
    expect(spec.paths).toHaveProperty("/api/v1/proposals/analyze");
  });
});
