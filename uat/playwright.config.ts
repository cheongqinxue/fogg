import { defineConfig, devices } from "@playwright/test";
import { resolve } from "node:path";

const uatRoot = new URL("./", import.meta.url).pathname;
const repoRoot = resolve(uatRoot, "..");
const frontendRoot = resolve(repoRoot, "frontend/svelte");
const webPort = process.env.FRONTEND_WEB_PORT_DEBUG ?? "8081";
const baseURL = process.env.UAT_BASE_URL ?? `http://127.0.0.1:${webPort}`;
const startsLocalFrontend = process.env.UAT_BASE_URL === undefined;
const runDirectory = process.env.UAT_RUN_DIR
  ? resolve(process.env.UAT_RUN_DIR)
  : resolve(uatRoot, "results/_unassigned");

export default defineConfig({
  testDir: "./scripts",
  testMatch: "**/*.spec.ts",
  outputDir: resolve(runDirectory, "artifacts/playwright"),
  reporter: [["list"]],
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL,
    trace: "off",
    screenshot: "off",
    video: "off",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  ...(startsLocalFrontend
    ? {
        webServer: {
          command: `npm run dev -- --host 127.0.0.1 --strictPort --port ${webPort}`,
          cwd: frontendRoot,
          url: baseURL,
          reuseExistingServer: !process.env.CI,
          timeout: 120_000,
        },
      }
    : {}),
});
