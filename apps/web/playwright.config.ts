import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "../../tests/e2e",
  testMatch: "web*.spec.ts",
  workers: 1,
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.WEB_BASE_URL ?? "http://127.0.0.1:18440",
    channel: process.env.WEB_CHROME_CHANNEL || undefined,
  },
});
