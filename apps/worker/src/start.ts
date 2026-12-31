import { connect } from "inngest/connect";
import { inngest } from "./inngest.ts";

/**
 * Inngest Connect worker entrypoint (uses INNGEST_DEV=1 for local Dev Server).
 * Workflow functions are registered once implemented in src/workflow.ts.
 */
async function main(): Promise<void> {
  const functions: Parameters<typeof connect>[0]["apps"][number]["functions"] = [];
  const connection = await connect({
    apps: [{ client: inngest, functions }],
  });
  process.stdout.write(
    `[worker] Connected Inngest client '${inngest.id}' (${connection.state}) with ${functions.length} workflow(s).\n`,
  );
}

await main();
