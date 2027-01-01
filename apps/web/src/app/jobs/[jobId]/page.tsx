import { JobStatusPanel } from "@/components/job-status";

export const dynamic = "force-dynamic";

export default async function JobStatusPage(context: {
  readonly params: Promise<{ readonly jobId: string }>;
}) {
  const { jobId } = await context.params;
  return (
    <main style={{ maxWidth: "720px", margin: "0 auto" }}>
      <h1>ジョブ状態</h1>
      <JobStatusPanel initial={{ jobId, status: "queued" }} />
    </main>
  );
}
