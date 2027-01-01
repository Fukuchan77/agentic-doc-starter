import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  retries: 0,
  outputDir: "../../manual-results/playwright-output",
  reporter: [
    ["list"],
    ["html", { outputFolder: "../../manual-results/playwright-report", open: "never" }],
  ],
  use: {
    baseURL: "http://127.0.0.1:3000",
    trace: "retain-on-failure",
  },
});
