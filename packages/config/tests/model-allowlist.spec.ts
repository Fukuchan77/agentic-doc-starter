import { describe, expect, it } from "vitest";
import { assertAllowedChatModel } from "../src/model-allowlist.ts";

describe("model-allowlist", () => {
  it("accepts approved local Granite 4.2 model", () => {
    expect(assertAllowedChatModel("ollama:granite4.2:8b")).toBe("ollama:granite4.2:8b");
  });

  it("rejects non-allowlisted models", () => {
    expect(() => assertAllowedChatModel("ollama:unknown-model")).toThrow(/allowlist/);
  });
});
