import { NextResponse } from "next/server";

export interface ApiErrorBody {
  readonly code: string;
  readonly message: string;
  readonly issues?: readonly unknown[];
}

export const NO_STORE_HEADERS = {
  "Cache-Control": "no-store",
} as const;

export function jsonNoStore(body: unknown, status = 200): NextResponse {
  return NextResponse.json(body, {
    status,
    headers: NO_STORE_HEADERS,
  });
}

export function noContentNoStore(): NextResponse {
  return new NextResponse(null, {
    status: 204,
    headers: NO_STORE_HEADERS,
  });
}

export function errorResponse(
  status: number,
  code: string,
  message: string,
  issues?: readonly unknown[],
): NextResponse {
  const body: ApiErrorBody =
    issues !== undefined && issues.length > 0 ? { code, message, issues } : { code, message };
  return jsonNoStore(body, status);
}
