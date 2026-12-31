export const ROLES = ["requester", "approver", "workflow"] as const;

export type Role = (typeof ROLES)[number];

export interface CallerContext {
  readonly tenantId: string;
  readonly actorId: string;
  readonly roles: readonly Role[];
}

export function contextHeaders(ctx: CallerContext): Record<string, string> {
  return {
    "X-Dev-Tenant-Id": ctx.tenantId,
    "X-Dev-Actor-Id": ctx.actorId,
    "X-Dev-Roles": ctx.roles.join(","),
  };
}
