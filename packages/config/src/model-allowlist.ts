/**
 * Single source of truth for allowed US/EU/JP LLM and embedding model IDs.
 * Hardcoding model IDs outside this file (and Python config SSOT) is forbidden.
 */

export type ModelProfile = "fast" | "reasoning";

export const ALLOWED_CHAT_MODELS = [
  // Local (Ollama / MLX) — IBM (US) & Google (US)
  "ollama:granite4.2:8b",
  "ollama:granite4.2:3b",
  "ollama:gemma4:e2b-mlx",
  "ollama:gemma4:e4b-mlx",
  "mlx:ibm-granite/granite-4.2-8b-q4-mlx",
  // Production cloud (US / EU)
  "azure:gpt-5-mini",
  "azure:gpt-5",
  "anthropic:claude-haiku",
  "anthropic:claude-sonnet",
  "google:gemini-flash",
  "google:gemini-pro",
] as const;

export type AllowedChatModel = (typeof ALLOWED_CHAT_MODELS)[number];

export const ALLOWED_EMBEDDING_MODELS = [
  "hf_local:ibm-granite/granite-embedding-311m-multilingual-r2",
  "hf_local:cl-nagoya/ruri-v3-310m",
  "ollama:embeddinggemma",
  "ollama:granite-embedding:278m",
  "azure:text-embedding-3-large",
  "cohere:embed-v4",
] as const;

export type AllowedEmbeddingModel = (typeof ALLOWED_EMBEDDING_MODELS)[number];

const CHAT_MODEL_SET: ReadonlySet<string> = new Set(ALLOWED_CHAT_MODELS);

export function assertAllowedChatModel(modelSpec: string): AllowedChatModel {
  if (!CHAT_MODEL_SET.has(modelSpec)) {
    throw new Error(
      `Model '${modelSpec}' is not in the US/EU/JP allowlist (packages/config/src/model-allowlist.ts).`,
    );
  }
  return modelSpec as AllowedChatModel;
}

export function resolveChatModelFromEnv(profile: ModelProfile): AllowedChatModel {
  const envKey = profile === "fast" ? "LLM_PROFILE_FAST" : "LLM_PROFILE_REASONING";
  const raw = process.env[envKey] ?? "ollama:granite4.2:8b";
  return assertAllowedChatModel(raw);
}
