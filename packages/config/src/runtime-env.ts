import { z } from "zod";

const HttpUrlSchema = z
  .string()
  .url()
  .refine(
    (value) => value.startsWith("http://") || value.startsWith("https://"),
    "URL must use http:// or https://",
  );

export const RuntimeEnvSchema = z.object({
  AGENT_API_BASE_URL: HttpUrlSchema,
  DOC_SERVICE_BASE_URL: HttpUrlSchema,
  AZURE_STORAGE_CONNECTION_STRING: z.string().min(1),
  BLOB_CONTAINER: z.string().min(1).default("documents"),
  INNGEST_DEV: z.enum(["0", "1"]).optional(),
  INNGEST_BASE_URL: HttpUrlSchema,
  // Required: a missing value must not enable local-only features such as dev identities.
  APP_ENV: z.enum(["local", "staging", "production"]),
});

export type RuntimeEnv = z.infer<typeof RuntimeEnvSchema>;

export function parseRuntimeEnv(env: Record<string, string | undefined> = process.env): RuntimeEnv {
  return RuntimeEnvSchema.parse(env);
}
