import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { JobRequestedEventSchema, MoneyStrSchema } from "../src/workflows.ts";

const GEN_DIR = resolve(import.meta.dirname, "../src/generated");
const OPENAPI_PATH = resolve(GEN_DIR, "api-service.openapi.snapshot.json");
const API_TYPES_PATH = resolve(GEN_DIR, "api-service.ts");
const SCHEMAS_PKG_PATH = resolve(import.meta.dirname, "../package.json");
const ROOT_PKG_PATH = resolve(import.meta.dirname, "../../../package.json");

const REQUIRED_PATHS = [
  "/api/v1/proposals/analyze",
  "/api/v1/approvals/decide",
  "/api/v1/jobs",
  "/api/v1/approvals/pending",
  "/api/v1/jobs/{job_id}/ledger",
  "/api/v1/jobs/{job_id}/commit",
];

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

  it("requires generated OpenAPI 3.1 snapshot with all core paths and string money", () => {
    expect(existsSync(OPENAPI_PATH)).toBe(true);
    const snapshot = readFileSync(OPENAPI_PATH, "utf-8");
    // The Zod and Agent API money patterns must stay identical.
    expect(snapshot).toContain(JSON.stringify("^-?[0-9]{1,15}(\\.[0-9]{1,4})?$"));
    const spec = JSON.parse(snapshot) as {
      openapi?: string;
      paths?: Record<string, unknown>;
      components?: { schemas?: Record<string, { properties?: Record<string, { type?: string }> }> };
    };
    expect(spec.openapi).toMatch(/^3\.1\./);
    for (const path of REQUIRED_PATHS) {
      expect(spec.paths).toHaveProperty(path);
    }

    const schemas = spec.components?.schemas ?? {};
    for (const [name, schema] of Object.entries(schemas)) {
      for (const field of ["subtotal_amount", "tax_amount", "total_amount"]) {
        const prop = schema.properties?.[field];
        if (prop) {
          expect(prop.type, `${name}.${field} must be string`).toBe("string");
        }
      }
    }
  });

  it("marks generated TypeScript file as auto-generated and keeps TS 6.0.3 pin", () => {
    expect(existsSync(API_TYPES_PATH)).toBe(true);
    const generatedTs = readFileSync(API_TYPES_PATH, "utf-8");
    expect(generatedTs).toContain("Do not make direct changes to the file.");
    expect(generatedTs).not.toMatch(/\b(subtotal_amount|tax_amount|total_amount)\??:\s*number/);

    const schemasPkg = JSON.parse(readFileSync(SCHEMAS_PKG_PATH, "utf-8")) as {
      devDependencies?: Record<string, string>;
    };
    const rootPkg = JSON.parse(readFileSync(ROOT_PKG_PATH, "utf-8")) as {
      devDependencies?: Record<string, string>;
    };
    expect(schemasPkg.devDependencies?.typescript).toBe("6.0.3");
    expect(rootPkg.devDependencies?.typescript).toMatch(/^\^7\./);
  });
});
