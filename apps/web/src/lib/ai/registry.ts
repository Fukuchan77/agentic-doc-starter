import { type ModelProfile, resolveChatModelFromEnv } from "@starter/config/model-allowlist";

export interface ResolvedModelTarget {
  readonly provider: string;
  readonly modelId: string;
  readonly spec: string;
}

/**
 * Resolve an allowlisted chat model for Vercel AI SDK route handlers.
 */
export function resolveUiModelTarget(profile: ModelProfile): ResolvedModelTarget {
  const spec = resolveChatModelFromEnv(profile);
  const sep = spec.indexOf(":");
  const provider = sep >= 0 ? spec.slice(0, sep) : "ollama";
  const modelId = sep >= 0 ? spec.slice(sep + 1) : spec;
  return { provider, modelId, spec };
}
