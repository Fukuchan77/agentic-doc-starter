import { NextResponse } from "next/server";
import { DEV_IDENTITY_COOKIE, DevIdentitySchema, isLocalAppEnv } from "@/lib/access/identity";
import { errorResponse, NO_STORE_HEADERS } from "@/lib/http";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<NextResponse> {
  if (!isLocalAppEnv()) {
    return errorResponse(404, "NOT_FOUND", "Endpoint is not available");
  }

  const body: unknown = await request.json().catch(() => undefined);
  const parsed = DevIdentitySchema.safeParse(body);
  if (!parsed.success) {
    return errorResponse(
      400,
      "INVALID_JOB_PAYLOAD",
      "Invalid dev identity payload",
      parsed.error.issues,
    );
  }

  const response = new NextResponse(null, {
    status: 204,
    headers: NO_STORE_HEADERS,
  });
  response.cookies.set(DEV_IDENTITY_COOKIE, JSON.stringify(parsed.data), {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
  });
  return response;
}
