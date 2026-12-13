import { expect, test } from "@playwright/test";

// Page-load performance on demo data: each page must finish loading its data (network idle) within
// the budget. Timings are printed so runs can be compared; see PROGRESS.md for recorded numbers.
const BUDGET_MS = Number(process.env.YS_PAGE_BUDGET_MS ?? 3000);
const PAGES = ["/", "/experiments", "/traces", "/failures", "/evaluations", "/costs", "/roi", "/summary", "/optimization"];

test("pages load within the budget on demo data", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: "Demo data" }).click();
  await page.waitForLoadState("networkidle");
  const timings: Record<string, number> = {};
  for (const path of PAGES) {
    const start = Date.now();
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    timings[path] = Date.now() - start;
  }
  console.log("page load ms:", JSON.stringify(timings));
  for (const [path, ms] of Object.entries(timings)) expect(ms, `${path} took ${ms} ms`).toBeLessThan(BUDGET_MS);
});
