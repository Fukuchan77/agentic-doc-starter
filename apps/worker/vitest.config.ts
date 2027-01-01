import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    sequence: {
      shuffle: true,
    },
    coverage: {
      provider: "v8",
      include: ["src/workflow.ts", "src/steps/**"],
      thresholds: {
        branches: 80,
      },
    },
    projects: [
      {
        test: {
          name: "unit",
          include: ["tests/unit/**/*.spec.ts"],
          sequence: {
            shuffle: true,
          },
        },
      },
      {
        test: {
          name: "integration",
          include: ["tests/integration/**/*.spec.ts"],
          testTimeout: 60_000,
          // Hooks start both Python services and wait up to 60 seconds for each READY line.
          hookTimeout: 70_000,
          sequence: {
            shuffle: true,
          },
        },
      },
    ],
  },
});
