import { JobRequestedEventSchema } from "@starter/schemas/workflows";
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/**
 * BFF endpoint that validates incoming job submission contracts before
 * dispatching to Inngest (apps/worker).
 */
export async function POST(request: Request): Promise<NextResponse> {
  // A malformed body becomes `undefined` and fails validation below (400, not 500).
  const body: unknown = await request.json().catch(() => undefined);
  const parsed = JobRequestedEventSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "INVALID_JOB_PAYLOAD", issues: parsed.error.issues },
      { status: 400, headers: { "Cache-Control": "no-store" } },
    );
  }

  return NextResponse.json(
    { status: "queued", jobId: parsed.data.jobId },
    { status: 202, headers: { "Cache-Control": "no-store" } },
  );
}
