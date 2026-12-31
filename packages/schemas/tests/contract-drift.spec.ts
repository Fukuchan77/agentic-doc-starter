import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { JobRequestedEventSchema, MoneyStrSchema } from "../src/workflows.ts";

describe("schema & contract discipline", () => {
  it("validates string-serialized decimal money without float drift", () => {
    expect(MoneyStrSchema.safeParse("128500.00").success).toBe(true);
    expect(MoneyStrSchema.safeParse("128,500").success).toBe(false);
  });

  it("limits money to 15 integer and 4 fraction digits", () => {
    expect(MoneyStrSchema.safeParse("999999999999999.9999").success).toBe(true);
    expect(MoneyStrSchema.safeParse("1000000000000000").success).toBe(false);
    expect(MoneyStrSchema.safeParse("1.00001").success).toBe(false);
  });

  it("validates engine-independent workflow events", () => {
    const jobId = "11111111-1111-4111-8111-111111111111";
    const parsed = JobRequestedEventSchema.safeParse({
      jobId,
      tenantId: "tenant-local",
      requesterId: "operator-1",
      documentBlobUri: `blob://documents/tenant-local/${jobId}/document.pdf`,
      documentSha256: "a".repeat(64),
      subtotalAmount: "100000",
      taxAmount: "10000",
      totalAmount: "110000",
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
    const snapshot = readFileSync(snapshotPath, "utf-8");
    // The Zod and Agent API money patterns must stay identical.
    expect(snapshot).toContain(JSON.stringify("^-?[0-9]{1,15}(\\.[0-9]{1,4})?$"));
    const spec = JSON.parse(snapshot) as {
      openapi?: string;
      paths?: Record<string, unknown>;
    };
    expect(spec.openapi).toMatch(/^3\.1\./);
    expect(spec.paths).toHaveProperty("/api/v1/proposals/analyze");
  });
});
