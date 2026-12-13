import { expect, test, type Page } from "@playwright/test";

// Phase 3 exit check on live data: workflow steps 10-15, an autonomous run, and imported runs with their
// source labels. Steps 1-9 are e2e/workflow.spec.ts. Paid steps here (a holdout validation and an
// autonomous run capped at $0.45) were estimated before running; see PROGRESS.md.
const EXP = process.env.YS_EXIT_EXPERIMENT ?? "Phase 2 exit check: single agent vs checked solver";
const CURRENT = "Checked solver v1 · deepseek-flash";

function noErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`${page.url()}: ${e.message}`));
  return errors;
}

async function source(page: Page, path: string, which: "Live data" | "Imported" | "Demo data") {
  await page.goto(path);
  await page.getByRole("radio", { name: which }).click();
}

async function waitFor(page: Page, check: () => Promise<boolean>, minutes: number) {
  const until = Date.now() + minutes * 60_000;
  while (Date.now() < until) {
    await page.waitForLoadState("networkidle").catch(() => {});
    await page.waitForTimeout(1500); // let data render after a reload
    if (await check()) return;
    await page.waitForTimeout(5000);
    await page.reload();
  }
  throw new Error("timed out");
}

test("imported LoLo and 9to5 runs appear with their source labels", async ({ page }) => {
  const errors = noErrors(page);
  await page.goto("/integrations");
  for (const name of ["LoLo", "9to5"]) {
    const panel = page.locator("section", { has: page.getByRole("heading", { name, exact: true }) });
    await panel.getByRole("button", { name: /Import/ }).click();
    await expect(panel.getByText(/^Last import /)).toBeVisible();
  }
  await expect(page.getByText("Subscription").first()).toBeVisible();

  await source(page, "/", "Imported");
  await expect(page.getByText(/Runs imported read-only from LoLo and 9to5/)).toBeVisible();
  await expect(page.getByText("Subscription", { exact: true })).toBeVisible(); // never $0
  await source(page, "/traces", "Imported");
  await expect(page.getByText("Imported · LoLo").first()).toBeVisible();
  await expect(page.getByText("Imported · 9to5").first()).toBeVisible();
  // A 9to5 job opens with its per-agent steps.
  await page.getByRole("combobox", { name: "Experiment" }).selectOption({ label: "9to5: job history" });
  await page.getByRole("link", { name: /^#\d+$/ }).first().click();
  await expect(page.getByRole("heading", { name: "Imported from 9to5" })).toBeVisible();
  await expect(page.getByText("Architect").first()).toBeVisible();
  // Live and demo views don't show imported runs.
  await source(page, "/traces", "Live data");
  await expect(page.getByText("Imported · LoLo")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("workflow steps 10-15 on live data", async ({ page }) => {
  test.setTimeout(30 * 60_000);
  const errors = noErrors(page);

  // 10. Investigate failed executions.
  await source(page, "/failures", "Live data");
  await page.getByRole("combobox", { name: "Experiment" }).selectOption({ label: EXP });
  await page.getByRole("link", { name: /^#\d+$/ }).first().click();
  await expect(page.getByRole("heading", { name: /^Why it failed: / })).toBeVisible();

  // 11. Identify performance bottlenecks.
  await source(page, "/experiments", "Live data");
  await page.getByRole("link", { name: EXP }).click();
  await page.getByRole("tab", { name: "Bottlenecks" }).click();
  await expect(page.getByRole("heading", { name: "Findings" })).toBeVisible();
  await expect(page.getByText(/accounts for \d+% of agent (cost|time)/).first()).toBeVisible();

  // 12. Receive evidence-based optimization recommendations.
  await source(page, "/optimization", "Live data");
  await page.getByRole("button", { name: "Analyze" }).click();
  await page.getByLabel("Current configuration").selectOption({ label: CURRENT });
  await page.getByRole("button", { name: "Analyze" }).click();
  const rec = page.locator("article", { hasText: "Use fewer agents" }).first();
  await expect(rec).toBeVisible();
  for (const field of ["Expected cost change", "Quality impact", "Latency impact", "Sample size", "Uncertainty", "Risks"]) {
    await expect(rec.getByText(field)).toBeVisible();
  }
  await expect(rec.getByText("measured", { exact: true })).toBeVisible();
  await expect(rec.getByText("projection", { exact: true })).toBeVisible();

  // 13. Validate an optimized configuration (holdout split).
  await rec.getByRole("button", { name: "Validate on holdout" }).click();
  await expect(page).toHaveURL(/\/experiments\/\d+$/);
  const validationUrl = page.url();
  await page.getByRole("button", { name: "Start" }).click();
  await waitFor(page, async () => (await page.getByText("completed", { exact: true }).count()) > 0, 20);
  await page.goto("/optimization");
  await expect(page.getByText(/Validation experiment/).first()).toBeVisible();
  await expect(page.getByText(/· (validated|not validated):/).first()).toBeVisible();

  // 14. Calculate potential financial savings, from the validation experiment.
  const validationId = validationUrl.split("/").pop()!;
  await source(page, "/roi", "Live data");
  const sel = page.getByRole("combobox", { name: "Experiment (source of measurements)" });
  await sel.selectOption(validationId);
  await expect(page.getByText("Monthly savings").first()).toBeVisible();
  await expect(page.getByText("Annual savings").first()).toBeVisible();

  // 15. Export a professional executive report.
  await source(page, "/reports", "Live data");
  await page.getByRole("combobox", { name: "Experiment" }).selectOption(validationId);
  await page.getByRole("button", { name: "Generate report" }).click();
  await expect(page.getByRole("heading", { name: "Optimization recommendations" })).toBeVisible();
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "PDF", exact: true }).click()]);
  expect(dl.suggestedFilename()).toMatch(/\.pdf$/);
  expect(errors).toEqual([]);
});

test("an autonomous run keeps only changes whose CI clears the target, then validates on holdout", async ({ page }) => {
  test.setTimeout(40 * 60_000);
  const errors = noErrors(page);
  await page.goto("/autonomous");
  await page.getByRole("button", { name: /New autonomous run|Start one/ }).first().click();
  await page.getByLabel("Name").fill(`Exit check: cut cost per success ${Date.now()}`);
  await page.getByLabel("Baseline architecture").selectOption({ label: "Checked solver v1 (4 agents)" });
  await page.getByRole("checkbox", { name: "Single Agent", exact: true }).check();
  await page.getByRole("checkbox", { name: "Two Agents", exact: true }).check();
  await page.getByLabel("Spend limit ($)").fill("0.45");
  await page.getByLabel("Max iterations").fill("2");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page).toHaveURL(/\/autonomous\/\d+$/);
  await waitFor(page, async () => (await page.getByText(/^(completed|stopped|failed)$/).count()) > 0, 35);
  await expect(page.getByText("completed", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/^Baseline: /)).toBeVisible();
  await expect(page.getByText(/(Accepted|Rejected): /).first()).toBeVisible();
  await expect(page.getByText(/95% CI/).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Holdout validation" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Configuration versions" })).toBeVisible();
  expect(errors).toEqual([]);
});
