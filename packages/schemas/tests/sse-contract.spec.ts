import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { JobProgressEventSchema } from "../src/workflows.ts";

const SSE_SCHEMA_PATH = resolve(
  import.meta.dirname,
  "../src/generated/api-service.sse-events.schema.json",
);

interface JsonSchemaDef {
  properties?: Record<string, unknown>;
}

interface SseJsonSchema {
  $defs?: Record<string, JsonSchemaDef>;
  discriminator?: {
    mapping?: Record<string, string>;
  };
}

describe("SSE contract parity between Agent API schema and Zod", () => {
  it("matches event type set and per-event property keys", () => {
    expect(existsSync(SSE_SCHEMA_PATH)).toBe(true);
    const schema = JSON.parse(readFileSync(SSE_SCHEMA_PATH, "utf-8")) as SseJsonSchema;
    const mapping = schema.discriminator?.mapping ?? {};
    const defs = schema.$defs ?? {};

    const apiTypes = new Set(Object.keys(mapping));
    const expectedTypes = new Set(["step_started", "approval_required", "completed", "failed"]);
    expect(apiTypes).toEqual(expectedTypes);

    const zodOptions = JobProgressEventSchema.options;
    const zodByType = new Map<string, string[]>();
    for (const option of zodOptions) {
      const typeLiteral = option.shape.type.value;
      zodByType.set(typeLiteral, Object.keys(option.shape).sort());
    }

    expect(new Set(zodByType.keys())).toEqual(expectedTypes);

    for (const [eventType, ref] of Object.entries(mapping)) {
      const defName = ref.replace("#/$defs/", "");
      const apiKeys = Object.keys(defs[defName]?.properties ?? {}).sort();
      const zodKeys = zodByType.get(eventType);
      expect(zodKeys, `keys for ${eventType}`).toEqual(apiKeys);
    }
  });
});
