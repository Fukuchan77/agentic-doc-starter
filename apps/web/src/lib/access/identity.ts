import { type CallerContext, ROLES } from "@starter/service-clients/context";
import { z } from "zod";

export const DEV_IDENTITY_COOKIE = "dev-identity";

export const DevIdentitySchema = z.object({
  tenantId: z.string().min(1).max(128),
  actorId: z.string().min(1).max(128),
  roles: z.array(z.enum(ROLES)).min(1),
});

export function isLocalAppEnv(env: Record<string, string | undefined> = process.env): boolean {
  return env.APP_ENV === "local";
}

function assertLocalAppEnv(env: Record<string, string | undefined> = process.env): void {
  if (!isLocalAppEnv(env)) {
    throw new Error("Dev identity guard is only permitted when APP_ENV=local");
  }
}

function readCookieValue(cookieHeader: string | null, name: string): string | null {
  if (!cookieHeader) {
    return null;
  }
  const parts = cookieHeader.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    const eqIdx = trimmed.indexOf("=");
    if (eqIdx === -1) {
      continue;
    }
    const key = trimmed.slice(0, eqIdx).trim();
    if (key === name) {
      try {
        return decodeURIComponent(trimmed.slice(eqIdx + 1).trim());
      } catch {
        // Malformed percent-encoding is treated like a missing cookie.
        return null;
      }
    }
  }
  return null;
}

export function currentCaller(
  request: Request,
  env: Record<string, string | undefined> = process.env,
): CallerContext | null {
  assertLocalAppEnv(env);
  const raw = readCookieValue(request.headers.get("cookie"), DEV_IDENTITY_COOKIE);
  if (raw === null) {
    return null;
  }

  let parsedJson: unknown;
  try {
    parsedJson = JSON.parse(raw);
  } catch {
    return null;
  }

  const parsed = DevIdentitySchema.safeParse(parsedJson);
  if (!parsed.success) {
    return null;
  }

  return {
    tenantId: parsed.data.tenantId,
    actorId: parsed.data.actorId,
    roles: parsed.data.roles,
  };
}

export function hasRole(ctx: CallerContext, role: (typeof ROLES)[number]): boolean {
  return ctx.roles.includes(role);
}
