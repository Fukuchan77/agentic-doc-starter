#!/usr/bin/env node
import { readFileSync } from "node:fs";

const reportPaths = process.argv.slice(2);

if (reportPaths.length === 0) {
  console.error("Usage: node scripts/assert-no-skipped-tests.mjs <vitest-report.json>...");
  process.exit(2);
}

let violations = 0;

for (const reportPath of reportPaths) {
  let raw;
  try {
    raw = readFileSync(reportPath, "utf8");
  } catch (error) {
    console.error(`Failed to read Vitest report "${reportPath}": ${error.message}`);
    process.exit(2);
  }

  let data;
  try {
    data = JSON.parse(raw);
  } catch (error) {
    console.error(`Failed to parse Vitest report "${reportPath}" as JSON: ${error.message}`);
    process.exit(2);
  }

  if (
    data === null ||
    typeof data !== "object" ||
    typeof data.numPendingTests !== "number" ||
    typeof data.numTodoTests !== "number"
  ) {
    console.error(
      `Invalid Vitest report "${reportPath}": missing numeric numPendingTests or numTodoTests`,
    );
    process.exit(2);
  }

  if (data.numPendingTests > 0 || data.numTodoTests > 0) {
    console.error(
      `Skipped or todo tests found in "${reportPath}": pending=${data.numPendingTests}, todo=${data.numTodoTests}`,
    );
    violations += 1;
  }
}

if (violations > 0) {
  process.exit(1);
}

process.exit(0);
