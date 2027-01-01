import { connect } from "inngest/connect";
import { createWorkflowDeps } from "./deps.ts";
import { inngest } from "./inngest.ts";
import { createDocumentReviewWorkflow } from "./workflow.ts";

/**
 * Inngest Connect worker entrypoint (uses INNGEST_DEV=1 for local Dev Server).
 */
async function main(): Promise<void> {
  const deps = createWorkflowDeps();
  const functions = [createDocumentReviewWorkflow(inngest, deps)];
  const connection = await connect({
    apps: [{ client: inngest, functions }],
  });
  process.stdout.write(
    `[worker] Connected Inngest client '${inngest.id}' (${connection.state}) with ${functions.length} workflow(s).\n`,
  );
}

await main();
