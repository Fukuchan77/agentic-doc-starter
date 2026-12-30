import { documentReviewWorkflow, inngest } from "./inngest.ts";

/**
 * Placeholder entrypoint for Inngest Connect / dev server registration.
 */
function main(): void {
  const registered = [documentReviewWorkflow.id()];
  process.stdout.write(
    `[worker] Initialized Inngest client '${inngest.id}' with workflows: ${registered.join(", ")}\n`,
  );
}

main();
