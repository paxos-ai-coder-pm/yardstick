import { expect, test } from "@playwright/test";

// Phase 1 exit check: success-workflow steps 1-9, live, on whatever provider the API defaults to.
test("steps 1-9: build, run, watch and compare a live experiment", async ({ page }) => {
  // 1. Launch Yardstick.
  await page.goto("/");
  await expect(page.locator("h1", { hasText: "Dashboard" })).toBeVisible();

  // 2. Connect an AI provider: whichever one live runs default to (DeepSeek when its key is set).
  const mode = await (await page.request.get(`${process.env.API_URL ?? "http://localhost:8000"}/api/mode`)).json();
  const names: Record<string, string> = { deepseek: "DeepSeek", anthropic: "Anthropic", lmstudio: "LM Studio" };
  await page.goto("/settings");
  const card = page.locator("div.rounded-lg").filter({ has: page.getByText(names[mode.default_provider], { exact: true }) }).first();
  await expect(card.getByText(/models available/)).toBeVisible({ timeout: 30_000 });
  await card.getByRole("button", { name: "Discover models" }).click();
  await expect(page.getByText(/Found \d+ models/)).toBeVisible();

  // 3. Select a benchmark dataset.
  await page.goto("/experiments/new");
  await expect(page.locator("label").filter({ hasText: /^Dataset/ }).locator("select")).toContainText("Yardstick Core Benchmark");
  // Keep the live run short: one deterministic task.
  for (const key of ["LOG-02", "PM-01"]) await page.locator("label", { hasText: key }).getByRole("checkbox").uncheck();
  await expect(page.getByText("1 tasks selected.")).toBeVisible();

  // 4 and 5. Single-agent and eight-agent configurations.
  const arms = page.locator("select").filter({ has: page.locator("option", { hasText: "Eight Agents" }) });
  await expect(arms).toHaveCount(2);
  await expect(arms.nth(0).locator("option:checked")).toContainText("Single Agent");
  await expect(arms.nth(1).locator("option:checked")).toContainText("Eight Agents");

  // 6. Business constraints and evaluation metrics.
  await page.getByLabel("Min success rate (0–1)").fill("0.8");
  await page.getByLabel("Max P95 latency (s)").fill("600");
  await expect(page.getByRole("checkbox", { name: "Cost per successful task" })).toBeChecked();

  // 7. Execute a controlled experiment.
  await page.getByLabel("Name", { exact: true }).fill(`E2E single vs eight ${Date.now()}`);
  await page.getByLabel("Business hypothesis").fill("Eight agents match one agent on an easy task at higher latency.");
  await expect(page.getByText("Within budget")).toBeVisible();
  await page.getByRole("button", { name: "Create and start" }).click();
  await page.waitForURL(/\/experiments\/\d+$/);

  // 8. Monitor agent execution in real time.
  // Hosted runs can finish in a second or two, so the page must show them even if it connects late.
  await expect(page.getByText(/Started MR-02/).first()).toBeVisible({ timeout: 120_000 });
  await expect(page.locator(".react-flow__node")).not.toHaveCount(0);
  await expect(page.getByText(/^(Executing|Planning|Reviewing|Completed)$/).first()).toBeVisible({ timeout: 120_000 });
  await page.screenshot({ path: "e2e-live.png" });

  // 9. Compare cost, quality, reliability and latency.
  await expect(page.getByText("completed", { exact: true }).first()).toBeVisible({ timeout: 15 * 60_000 });
  await page.getByRole("tab", { name: "Comparison" }).click();
  const table = page.locator("table").first();
  await expect(table.getByText("Single agent")).toBeVisible();
  await expect(table.getByText("Eight agents")).toBeVisible();
  await expect(table.getByText("baseline", { exact: true })).toBeVisible();
  await expect(table.getByRole("columnheader", { name: "Cost / success" })).toBeVisible();
  await expect(table.getByRole("columnheader", { name: "P50 / P95" })).toBeVisible();
  await page.screenshot({ path: "e2e-compare.png", fullPage: true });
});
