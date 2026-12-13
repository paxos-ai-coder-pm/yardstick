import { defineConfig } from "@playwright/test";

// Expects the web app on :3000 and the API on :8000 (docker compose up, or the dev servers).
export default defineConfig({
  testDir: "e2e",
  timeout: 20 * 60 * 1000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: process.env.BASE_URL ?? "http://localhost:3000", viewport: { width: 1440, height: 900 }, screenshot: "only-on-failure" },
});
