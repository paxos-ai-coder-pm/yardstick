import { expect, test } from "@playwright/test";

test("dashboard works on demo data with no keys", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await page.getByRole("radio", { name: "Demo data" }).click();
  await expect(page.getByText("You're looking at synthetic demo data")).toBeVisible();
  await expect(page.getByText("Total AI expenditure")).toBeVisible();
  await expect(page.getByText("Model leaderboard")).toBeVisible();
  // Filters change the numbers.
  const before = await page.getByText("Tasks executed").locator("..").innerText();
  await page.locator("label").filter({ hasText: /^Agents/ }).locator("select").selectOption("eight");
  await expect(page.getByText("Tasks executed").locator("..")).not.toHaveText(before);
  expect(errors).toEqual([]);
});

test("every page in the navigation loads", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`${page.url()}: ${e.message}`));
  await page.goto("/");
  const hrefs = await page.locator('nav[aria-label="Main"] a').evaluateAll((as) => as.map((a) => a.getAttribute("href")));
  for (const href of new Set(hrefs)) {
    await page.goto(href!);
    await expect(page.locator("h1")).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test("a demo experiment shows its comparison", async ({ page }) => {
  await page.goto("/experiments");
  await page.getByRole("radio", { name: "Demo data" }).click();
  await page.getByRole("link", { name: "Does adding agents help? (hosted-small)" }).click();
  await page.getByRole("tab", { name: "Comparison" }).click();
  await expect(page.getByText("Configuration comparison")).toBeVisible();
  await expect(page.getByText("baseline", { exact: true }).first()).toBeVisible();
});
