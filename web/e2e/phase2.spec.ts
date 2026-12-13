import { expect, test, type Page } from "@playwright/test";

// Phase 2 exit check, on live data. Needs a finished live experiment named below
// (see PROGRESS.md for how it was run) with at least one failed run.
const EXP = process.env.YS_EXIT_EXPERIMENT ?? "Phase 2 exit check: single agent vs checked solver";

async function live(page: Page, path: string) {
  await page.goto(path);
  await page.getByRole("radio", { name: "Live data" }).click();
}

function noErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`${page.url()}: ${e.message}`));
  return errors;
}

test("a failed live run shows its full trace and classification", async ({ page }) => {
  const errors = noErrors(page);
  await live(page, "/failures");
  await page.getByRole("combobox", { name: "Experiment" }).selectOption({ label: EXP });
  await expect(page.getByText("Why: failure types")).toBeVisible();
  await page.getByRole("link", { name: /^#\d+$/ }).first().click();
  await expect(page).toHaveURL(/\/traces\/\d+$/);
  await expect(page.getByRole("heading", { name: /^Why it failed: / })).toBeVisible();
  await expect(page.getByText("from recorded data")).toBeVisible();
  await expect(page.getByText("rule-based inference")).toBeVisible();
  await expect(page.getByText("AI-generated, can be wrong")).toBeVisible();
  await expect(page.getByText("Execution timeline")).toBeVisible();
  await expect(page.getByText("Execution replay")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Agent steps" })).toBeVisible();
  // Expand the first step: its inputs and outputs are there.
  await page.getByRole("button", { name: /stage 1/ }).first().click();
  await expect(page.getByText("system input").first()).toBeVisible();
  // Playback moves the graph.
  await page.getByRole("button", { name: "Play replay" }).click();
  await expect(page.getByRole("button", { name: "Pause replay" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("the comparison shows confidence intervals and test results", async ({ page }) => {
  const errors = noErrors(page);
  await live(page, "/experiments");
  await page.getByRole("link", { name: EXP }).click();
  await page.getByRole("tab", { name: "Comparison" }).click();
  await expect(page.getByText("Significance tests against the baseline")).toBeVisible();
  await expect(page.getByText(/McNemar's exact test/).first()).toBeVisible();
  await expect(page.getByText(/Paired permutation test/).first()).toBeVisible();
  await expect(page.getByText(/p-value/).first()).toBeVisible();
  await expect(page.getByText(/95% bootstrap confidence intervals/).first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("the ROI calculator shows every assumption and recomputes", async ({ page }) => {
  const errors = noErrors(page);
  await live(page, "/roi");
  const select = page.getByRole("combobox", { name: "Experiment (source of measurements)" });
  const value = await select.locator("option", { hasText: EXP }).first().getAttribute("value");
  await select.selectOption(value!);
  await expect(page.getByText("Monthly savings").first()).toBeVisible();
  for (const a of ["Monthly task volume", "Model pricing", "Human labor cost", "Electricity cost", "GPU utilization", "Infrastructure expenditure", "Implementation investment"]) {
    await expect(page.getByText(a, { exact: true }).first()).toBeVisible();
  }
  await expect(page.getByText("Measured inputs")).toBeVisible();
  await expect(page.getByText("Monte Carlo simulation", { exact: true })).toBeVisible();
  await expect(page.getByText("Sensitivity analysis", { exact: true })).toBeVisible();
  const kpi = page.getByText("Monthly operating cost", { exact: true }).first().locator("..").locator("..");
  const before = await kpi.innerText();
  await page.locator("#as-monthly_volume").fill("250000");
  await expect(kpi).not.toHaveText(before);
  expect(errors).toEqual([]);
});

test("a report exports in every format", async ({ page }) => {
  const errors = noErrors(page);
  await live(page, "/reports");
  await page.getByRole("combobox", { name: "Experiment" }).selectOption({ label: EXP });
  await page.getByRole("button", { name: "Generate report" }).click();
  await expect(page.getByRole("heading", { name: "Statistical analysis" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Implementation roadmap" })).toBeVisible();
  for (const [label, ext] of [["PDF", "pdf"], ["Excel", "xlsx"], ["CSV", "csv"], ["JSON", "json"]]) {
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: label, exact: true }).click()]);
    expect(dl.suggestedFilename()).toMatch(new RegExp(`\\.${ext}$`));
    const path = await dl.path();
    expect(path).toBeTruthy();
  }
  expect(errors).toEqual([]);
});

test("a custom workflow is built on the canvas and saved", async ({ page }) => {
  const errors = noErrors(page);
  await page.goto("/agents");
  await page.getByRole("button", { name: "New workflow" }).click();
  const name = `E2E workflow ${Date.now()}`;
  await page.getByLabel("Workflow name").fill(name);
  // Drag a checker from the palette onto the canvas.
  const canvas = page.locator(".react-flow__pane");
  await page.getByRole("button", { name: "Checker" }).dragTo(canvas, { targetPosition: { x: 300, y: 300 } });
  await expect(page.locator(".react-flow__node")).toHaveCount(3);
  // An unconnected agent makes the workflow invalid...
  await expect(page.getByText(/output isn't used by any agent/)).toBeVisible();
  // ...until its output feeds the reviewer: drag from the checker's output handle to the reviewer's input.
  const checker = page.locator(".react-flow__node", { hasText: "checker" });
  const reviewer = page.locator(".react-flow__node", { hasText: "reviewer" });
  await page.locator(".react-flow__edge").first().waitFor();
  await checker.locator(".react-flow__handle-right").dragTo(reviewer.locator(".react-flow__handle-left"));
  await expect(page.getByText("Valid workflow")).toBeVisible();
  await expect(page.getByText(/in parallel/).first()).toBeVisible();
  await page.getByRole("button", { name: "Save version" }).click();
  await expect(page.getByRole("button", { name: new RegExp(`${name} v1`) })).toBeVisible();
  expect(errors).toEqual([]);
});

test("the executive summary loads for live data", async ({ page }) => {
  const errors = noErrors(page);
  await live(page, "/summary");
  await expect(page.getByRole("heading", { name: "Executive summary", level: 2 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Projected annual savings" })).toBeVisible();
  expect(errors).toEqual([]);
});
